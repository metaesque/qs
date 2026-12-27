"""Atomic mtime/size-keyed header cache for fast catalog listing and stats."""

import contextlib
import json
import os
from pathlib import Path
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .RawHeaderExtractor import RawHeaderExtractor
from mxy import qs  # ProviderSpec
from mxy.core import workspace  # AtomicFileWriter
from mxy.qs import takeout  # ProgressReporter
from mxy.qs.takeout.gemini import model, store  # Chat, Turn, IntermediaryStore


class HeaderCache:
    """Persists mtime/size-keyed chat headers across Tier-2 and mirror stores."""

    CACHE_SCHEMA_VERSION = 1
    CACHE_FILENAME = "catalog_headers.json"
    NOT_YET_BUNDLED = "(not yet bundled)"
    DIGEST_FILE_RE = re.compile(
        r"^chat_(.+?)_digest(?:_part(\d+)_of_(\d+))?\.md$"
    )
    ALNUM_CHARS = "abcdefghijklmnopqrstuvwxyz0123456789"
    SOURCE_FLAGS = {
        model.Turn.CAPTURE_GEMX_HARVEST: "H",
        model.Turn.CAPTURE_GEMX_LIVE: "L",
        model.Turn.CAPTURE_TAKEOUT: "T",
    }

    @classmethod
    def cachePath(cls, paths: Any) -> Path:
        """Return canonical catalog_headers.json path under Gemini stream dir."""
        return paths.streamDir(qs.Paths.STREAM_GEMINI) / cls.CACHE_FILENAME

    @classmethod
    def sourceFlag(cls, capture_source: str) -> str:
        """Map a normalized capture_source string to its 1-char H/L/T flag."""
        return cls.SOURCE_FLAGS.get(
            str(capture_source or "").strip().lower(), "?"
        )

    @classmethod
    def assignAccountCodes(cls, accounts: Sequence[str]) -> Dict[str, str]:
        """Assign deterministic collision-free 1-char codes for account slugs."""
        ordered = sorted({str(a).strip() for a in accounts if str(a).strip()})
        assigned: Dict[str, str] = {}
        used: set = set()
        for acct in ordered:
            chosen = next(
                (ch for ch in acct.lower() if ch.isalnum() and ch not in used),
                "",
            )
            if not chosen:
                chosen = next(
                    (ch for ch in cls.ALNUM_CHARS if ch not in used), "?"
                )
            assigned[acct] = chosen
            used.add(chosen)
        return assigned

    @classmethod
    def scanArtifactMaps(
        cls, paths: Any
    ) -> Tuple[
        Dict[str, Tuple[str, List[int]]], Dict[str, Tuple[str, List[int]]]
    ]:
        """Scan bundles/ and analysis/ into chat_id -> (rel_path, sig) maps."""
        digests: Dict[str, Tuple[str, List[int]]] = {}
        part_candidates: Dict[str, List[Tuple[str, str, List[int]]]] = {}
        b_dir = paths.bundles_dir()
        if b_dir.is_dir():
            b_rel = paths.format_lexical_rel(b_dir)
            with os.scandir(b_dir) as it:
                for entry in it:
                    if not entry.name.endswith(".md") or not entry.name.startswith(
                        "chat_"
                    ):
                        continue
                    m_dig = cls.DIGEST_FILE_RE.match(entry.name)
                    if not m_dig or not entry.is_file():
                        continue
                    st = entry.stat()
                    sig = [int(st.st_mtime_ns), int(st.st_size)]
                    cid = m_dig.group(1).lower()
                    rel = f"{b_rel}/{entry.name}"
                    if m_dig.group(2) is None:
                        digests[cid] = (rel, sig)
                    else:
                        part_candidates.setdefault(cid, []).append(
                            (entry.name, rel, sig)
                        )
        for cid, parts in part_candidates.items():
            if cid not in digests and parts:
                parts.sort(key=lambda item: item[0])
                digests[cid] = (parts[0][1], parts[0][2])

        transcripts: Dict[str, Tuple[str, List[int]]] = {}
        a_dir = paths.analysis_root_dir()
        if a_dir.is_dir():
            a_rel = paths.format_lexical_rel(a_dir)
            with os.scandir(a_dir) as it:
                for entry in it:
                    if entry.name.startswith((".", "_")) or not entry.is_dir():
                        continue
                    try:
                        st = os.stat(os.path.join(entry.path, "transcript.md"))
                    except OSError:
                        continue
                    transcripts[entry.name.lower()] = (
                        f"{a_rel}/{entry.name}/transcript.md",
                        [int(st.st_mtime_ns), int(st.st_size)],
                    )
        return digests, transcripts

    @classmethod
    def buildHeaderFromRaw(
        cls,
        paths: Any,
        account: str,
        fallback_cid: str,
        raw: Mapping[str, Any],
        inter_mt: float,
        mirror_mt: float,
        digest_info: Optional[Tuple[str, List[int]]] = None,
        transcript_info: Optional[Tuple[str, List[int]]] = None,
    ) -> Dict[str, Any]:
        """Extract canonical chat header from raw JSON without Turn hydration."""
        return RawHeaderExtractor.buildHeaderFromRaw(
            paths,
            account,
            fallback_cid,
            raw,
            inter_mt,
            mirror_mt,
            digest_info=digest_info,
            transcript_info=transcript_info,
        )

    @classmethod
    def buildHeaderChat(
        cls,
        paths: Any,
        account: str,
        chat: Any,
        inter_mt: float,
        mirror_mt: float,
        digest_info: Optional[Tuple[str, List[int]]] = None,
        transcript_info: Optional[Tuple[str, List[int]]] = None,
    ) -> Dict[str, Any]:
        """Compute canonical sortable header for one hydrated Chat object."""
        return RawHeaderExtractor.buildHeaderFromRaw(
            paths,
            account,
            chat.chat_id,
            RawHeaderExtractor.chatToRawView(chat),
            inter_mt,
            mirror_mt,
            digest_info=digest_info,
            transcript_info=transcript_info,
        )

    @classmethod
    def _inferSprintId(cls, chat: Any) -> Optional[str]:
        """Infer sprint_id from an in-memory Chat via RawHeaderExtractor."""
        return RawHeaderExtractor.inferSprintId(chat)

    @classmethod
    def hydrateChat(cls, paths: Any, account: str, chat_id: str) -> Optional[Any]:
        """Hydrate and merge a single Chat across Tier-2 and mirror stores."""
        inter = store.IntermediaryStore(paths, account)
        i_chat = inter.loadChat(chat_id)
        if i_chat is not None:
            i_chat.account = account
        m_json = paths.chat_mirrors_dir(account) / chat_id / "chat.json"
        if m_json.is_file():
            m_chat = model.Chat.fromDict(
                json.loads(m_json.read_text(encoding="utf-8"))
            )
            m_chat.account = account
            if i_chat is not None:
                m_chat.mergeChat(i_chat)
            return m_chat
        return i_chat

    @classmethod
    def _scanAccountFiles(
        cls, paths: Any, account: str
    ) -> Dict[str, Tuple[List[int], float, List[int], float]]:
        """Return chat_id -> (inter_sig, inter_mt, mirror_sig, mirror_mt)."""
        found: Dict[str, Tuple[List[int], float, List[int], float]] = {}
        inter_chats = (
            paths.streamDir(qs.Paths.STREAM_GEMINI, account) / "chats"
        )
        if inter_chats.is_dir():
            with os.scandir(inter_chats) as shards:
                for shard in shards:
                    if shard.name.startswith(".") or not shard.is_dir():
                        continue
                    with os.scandir(shard.path) as files:
                        for f_ent in files:
                            if (
                                not f_ent.name.endswith(".json")
                                or not f_ent.is_file()
                            ):
                                continue
                            st = f_ent.stat()
                            cid = f_ent.name[ : -5].lower()
                            found[cid] = (
                                [int(st.st_mtime_ns), int(st.st_size)],
                                float(st.st_mtime),
                                [0, 0],
                                0.0,
                            )
        m_root = paths.chat_mirrors_dir(account)
        if m_root.is_dir():
            with os.scandir(m_root) as dirs:
                for d_ent in dirs:
                    if d_ent.name.startswith((".", "_")) or not d_ent.is_dir():
                        continue
                    try:
                        st = os.stat(os.path.join(d_ent.path, "chat.json"))
                    except OSError:
                        continue
                    cid = d_ent.name.lower()
                    m_sig = [int(st.st_mtime_ns), int(st.st_size)]
                    prev = found.get(cid)
                    found[cid] = (
                        (prev[0], prev[1], m_sig, float(st.st_mtime))
                        if prev is not None
                        else ([0, 0], 0.0, m_sig, float(st.st_mtime))
                    )
        return found

    @classmethod
    def _loadRawCache(cls, cache_file: Path) -> Dict[str, Dict[str, Any]]:
        """Read persisted catalog_headers.json entries safely."""
        if not cache_file.is_file():
            return {}
        try:
            payload = json.loads(cache_file.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return {}
        if (
            not isinstance(payload, Mapping)
            or payload.get("schema_version") != cls.CACHE_SCHEMA_VERSION
        ):
            return {}
        entries = payload.get("entries")
        return dict(entries) if isinstance(entries, Mapping) else {}

    @classmethod
    def _applyArtRefresh(
        cls,
        entry: Dict[str, Any],
        d_info: Optional[Tuple[str, List[int]]],
        t_info: Optional[Tuple[str, List[int]]],
    ) -> bool:
        """Refresh bundle/transcript fields in place if signatures changed."""
        d_sig = d_info[1] if d_info is not None else [0, 0]
        t_sig = t_info[1] if t_info is not None else [0, 0]
        if (
            entry.get("_digest_sig") == d_sig
            and entry.get("_transcript_sig") == t_sig
        ):
            return False
        d_rel = d_info[0] if d_info is not None else None
        t_rel = t_info[0] if t_info is not None else None
        entry["digest_path"] = d_rel if d_rel is not None else cls.NOT_YET_BUNDLED
        entry["is_bundled"] = d_rel is not None
        entry["transcript_path"] = t_rel
        entry["has_transcript"] = t_rel is not None
        entry["has_artifact"] = (d_rel is not None) or (t_rel is not None)
        entry["_digest_sig"] = d_sig
        entry["_transcript_sig"] = t_sig
        return True

    @classmethod
    def _resolveAccountEntry(
        cls,
        paths: Any,
        acct: str,
        cid: str,
        sigs: Tuple[List[int], float, List[int], float],
        cached: Optional[Dict[str, Any]],
        d_info: Optional[Tuple[str, List[int]]],
        t_info: Optional[Tuple[str, List[int]]],
    ) -> Tuple[Optional[Dict[str, Any]], str, bool]:
        """Resolve one account chat header from warm cache or raw JSON."""
        i_sig, i_mt, m_sig, m_mt = sigs
        if (
            isinstance(cached, dict)
            and list(cached.get("_inter_sig") or []) == i_sig
            and list(cached.get("_mirror_sig") or []) == m_sig
            and all(k in cached for k in ("archetype", "sprint_id", "provider"))
        ):
            entry = dict(cached)
            refreshed = cls._applyArtRefresh(entry, d_info, t_info)
            return entry, ("refresh" if refreshed else "hit"), refreshed
        raw_chat = RawHeaderExtractor.loadRawPayload(
            paths, acct, cid, i_sig, m_sig
        )
        if raw_chat is None:
            return None, "skip", True
        entry = cls.buildHeaderFromRaw(
            paths, acct, cid, raw_chat, i_mt, m_mt, d_info, t_info
        )
        entry["_inter_sig"] = i_sig
        entry["_mirror_sig"] = m_sig
        return entry, "miss", True

    @classmethod
    def _collectAccountHeaders(
        cls,
        paths: Any,
        accounts: Sequence[str],
        persisted: Mapping[str, Dict[str, Any]],
        next_entries: Dict[str, Dict[str, Any]],
        progress: Any = None,
    ) -> Tuple[List[Dict[str, Any]], Dict[str, int], bool]:
        """Scan accounts, reuse valid cached entries, and rebuild misses."""
        rep = takeout.ProgressReporter.coerce(
            progress, use_scoped_default=False
        )
        ctx = (
            rep.subphase("Scanning catalog headers")
            if rep is not None
            else contextlib.nullcontext()
        )
        with ctx:
            digests, transcripts = cls.scanArtifactMaps(paths)
            acct_scans = [
                (acct, cls._scanAccountFiles(paths, acct)) for acct in accounts
            ]
            total = sum(len(sc) for _, sc in acct_scans)
            hits = misses = art_refreshes = idx = 0
            dirty = False
            collected: List[Dict[str, Any]] = []
            for acct, scanned in acct_scans:
                for cid, sigs in scanned.items():
                    idx += 1
                    key = f"{acct}::{cid}"
                    entry, kind, is_dirty = cls._resolveAccountEntry(
                        paths,
                        acct,
                        cid,
                        sigs,
                        persisted.get(key),
                        digests.get(cid),
                        transcripts.get(cid),
                    )
                    dirty = dirty or is_dirty
                    if entry is None:
                        continue
                    if kind == "refresh":
                        hits += 1
                        art_refreshes += 1
                    elif kind == "hit":
                        hits += 1
                    else:
                        misses += 1
                    next_entries[key] = entry
                    collected.append(
                        {k: v for k, v in entry.items() if not k.startswith("_")}
                    )
                    if rep is not None:
                        rep.emitSubstep(
                            f"Scanning catalog headers ({hits} warm, {misses} cold)",
                            current=idx,
                            total=total,
                        )
        counters = {
            "cache_hits": hits,
            "cache_misses": misses,
            "artifact_refreshes": art_refreshes,
        }
        return collected, counters, dirty

    @staticmethod
    def _dedupHeaders(
        collected: Sequence[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        """Deduplicate cross-account headers preferring named primary accounts."""
        grouped: Dict[str, List[Dict[str, Any]]] = {}
        for rec in collected:
            grouped.setdefault(rec["chat_id"], []).append(rec)
        deduped: List[Dict[str, Any]] = []
        for grp in grouped.values():
            grp.sort(
                key=lambda r: (
                    not (
                        r["account"] in ("default", "")
                        or r["account"].startswith(("u_", "gaia_"))
                    ),
                    r["sort_epoch"],
                    r["turn_count"],
                ),
                reverse=True,
            )
            deduped.append(grp[0])
        return deduped

    @classmethod
    def loadHeadersStats(
        cls,
        paths: Any,
        accounts: Sequence[str],
        dedup_cross_account: bool = False,
        progress: Any = None,
    ) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
        """Load warm cached chat headers, refreshing changed entries cleanly."""
        cache_file = cls.cachePath(paths)
        persisted = cls._loadRawCache(cache_file)
        scanned_set = {str(a).strip() for a in accounts if str(a).strip()}
        next_entries: Dict[str, Dict[str, Any]] = {
            k: v
            for k, v in persisted.items()
            if isinstance(v, dict) and v.get("account") not in scanned_set
        }
        collected, counters, scan_dirty = cls._collectAccountHeaders(
            paths, accounts, persisted, next_entries, progress=progress
        )
        dirty = (
            scan_dirty
            or (not cache_file.is_file() and bool(scanned_set))
            or (set(next_entries.keys()) != set(persisted.keys()))
        )
        wrote = False
        if dirty and (next_entries or cache_file.is_file()):
            try:
                cache_file.parent.mkdir(parents=True, exist_ok=True)
                workspace.AtomicFileWriter.write_json_atomic(
                    cache_file,
                    {
                        "schema_version": cls.CACHE_SCHEMA_VERSION,
                        "entries": next_entries,
                    },
                )
                wrote = True
            except OSError:
                wrote = False

        out = cls._dedupHeaders(collected) if dedup_cross_account else collected
        return out, {**counters, "persisted": int(wrote)}

    @classmethod
    def loadHeaders(
        cls,
        paths: Any,
        accounts: Sequence[str],
        dedup_cross_account: bool = False,
        progress: Any = None,
    ) -> List[Dict[str, Any]]:
        """Return warm cached chat header dicts across accounts."""
        headers, _ = cls.loadHeadersStats(
            paths,
            accounts,
            dedup_cross_account=dedup_cross_account,
            progress=progress,
        )
        return headers

    @classmethod
    def patchTitle(
        cls, paths: Any, account: str, chat_id: str, new_title: str
    ) -> Dict[str, Any]:
        """Patch one chat's title and file signatures in catalog_headers.json in O(1)."""
        acct = str(account or "").strip()
        cid = str(chat_id or "").strip().lower()
        title = str(new_title or "").strip()
        if not acct or not cid or not title:
            return {"ok": False, "updated": False, "cache_hit": False, "cache_path": ""}
        i_path = store.IntermediaryStore(paths, acct).chatPath(cid)
        m_path = paths.chat_mirrors_dir(acct) / cid / "chat.json"
        i_sig, i_mt = [0, 0], 0.0
        if i_path.is_file():
            st_i = i_path.stat()
            i_sig, i_mt = [int(st_i.st_mtime_ns), int(st_i.st_size)], float(st_i.st_mtime)
        m_sig, m_mt = [0, 0], 0.0
        if m_path.is_file():
            st_m = m_path.stat()
            m_sig, m_mt = [int(st_m.st_mtime_ns), int(st_m.st_size)], float(st_m.st_mtime)
        cache_file = cls.cachePath(paths)
        entries = cls._loadRawCache(cache_file)
        key = f"{acct}::{cid}"
        existing = entries.get(key)
        cache_hit = isinstance(existing, dict)
        if cache_hit:
            entry = dict(existing)
            entry["title"] = title
            entry["_inter_sig"] = i_sig
            entry["_mirror_sig"] = m_sig
            entries[key] = entry
        elif i_sig != [0, 0] or m_sig != [0, 0]:
            raw_chat = RawHeaderExtractor.loadRawPayload(paths, acct, cid, i_sig, m_sig)
            if raw_chat is None:
                return {"ok": False, "updated": False, "cache_hit": False, "cache_path": ""}
            entry = cls.buildHeaderFromRaw(paths, acct, cid, raw_chat, i_mt, m_mt)
            entry["title"] = title
            entry["_inter_sig"] = i_sig
            entry["_mirror_sig"] = m_sig
            entries[key] = entry
        else:
            return {"ok": False, "updated": False, "cache_hit": False, "cache_path": ""}
        try:
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            workspace.AtomicFileWriter.write_json_atomic(
                cache_file,
                {"schema_version": cls.CACHE_SCHEMA_VERSION, "entries": entries},
            )
            wrote = True
        except OSError:
            wrote = False
        return {
            "ok": wrote,
            "updated": wrote,
            "cache_hit": cache_hit,
            "cache_path": paths.format_lexical_rel(cache_file) if wrote else "",
        }

    @staticmethod
    def _rollupProviders(
        headers: Sequence[Mapping[str, Any]]
    ) -> Tuple[Dict[str, int], Dict[str, int], Dict[str, Dict[str, int]]]:
        """Aggregate per-provider chat, turn, and token counts across headers."""
        prov_chats: Dict[str, int] = {}
        prov_turns: Dict[str, int] = {}
        providers_map: Dict[str, Dict[str, int]] = {}
        for h in headers:
            prov = qs.ProviderSpec.normalize(h.get("provider"))
            t_cnt = int(h.get("turn_count") or 0)
            tok_cnt = int(h.get("total_tokens") or 0)
            prov_chats[prov] = prov_chats.get(prov, 0) + 1
            prov_turns[prov] = prov_turns.get(prov, 0) + t_cnt
            slot = providers_map.setdefault(
                prov, {"chat_count": 0, "turn_count": 0, "total_tokens": 0}
            )
            slot["chat_count"] += 1
            slot["turn_count"] += t_cnt
            slot["total_tokens"] += tok_cnt
        return prov_chats, prov_turns, providers_map

    @classmethod
    def buildStatsSummary(
        cls, paths: Any, account: str
    ) -> Optional[Dict[str, Any]]:
        """Synthesize fast account stats summary with per-provider counts."""
        base_idx = store.IntermediaryStore(paths, account).loadIndex()
        headers = cls.loadHeaders(paths, [account])
        if not headers and base_idx is None:
            return None
        base_tot = (base_idx or {}).get("totals") or {}
        firsts = [
            h["first_date_ymd"] for h in headers
            if h.get("first_date_ymd") and h["first_date_ymd"] != "0000-00-00"
        ]
        lasts = [
            h["date_ymd"] for h in headers
            if h.get("date_ymd") and h["date_ymd"] != "0000-00-00"
        ]
        snaps = sorted(
            set((base_idx or {}).get("ingested_snapshots") or ())
            | {s for h in headers for s in (h.get("snapshot_ids") or ())}
        )
        day_count = max(int(base_tot.get("day_count") or 0), len(set(firsts) | set(lasts)))
        prov_chats, prov_turns, providers_map = cls._rollupProviders(headers)
        sum_key = lambda k: sum(int(h.get(k) or 0) for h in headers)
        return {
            "account": account,
            "ingested_snapshots": snaps,
            "providers": providers_map,
            "totals": {
                "chat_count": len(headers),
                "turn_count": sum_key("turn_count"),
                "canvas_count": int(base_tot.get("canvas_count") or 0),
                "day_count": day_count,
                "first_date_ymd": min(firsts) if firsts else base_tot.get("first_date_ymd"),
                "last_date_ymd": max(lasts) if lasts else base_tot.get("last_date_ymd"),
                "prompt_chars": sum_key("prompt_chars"),
                "response_chars": sum_key("response_chars"),
                "attachment_count": sum_key("attachment_count"),
                "prompt_tokens": sum_key("prompt_tokens"),
                "thinking_tokens": sum_key("thinking_tokens"),
                "response_tokens": sum_key("response_tokens"),
                "total_tokens": sum_key("total_tokens"),
                "provider_counts": prov_chats,
                "provider_turn_counts": prov_turns,
            },
            "chats": sorted(headers, key=lambda h: (h["date_ymd"], h["chat_id"])),
        }

    # Legacy snake_case 1-line compatibility aliases.
    cache_path = cachePath
    source_flag = sourceFlag
    assign_account_codes = assignAccountCodes
    scan_artifact_maps = scanArtifactMaps
    build_header_from_raw = buildHeaderFromRaw
    build_header_from_chat = buildHeaderChat
    build_header_chat = buildHeaderChat
    hydrate_chat = hydrateChat
    load_headers_with_stats = loadHeadersStats
    load_headers_stats = loadHeadersStats
    load_headers = loadHeaders
    patch_title = patchTitle
    build_stats_summary = buildStatsSummary
    _infer_sprint_id = _inferSprintId
    _scan_account_chat_files = _scanAccountFiles
    _load_raw_cache_entries = _loadRawCache
    _apply_artifact_refresh = _applyArtRefresh
