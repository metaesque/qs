"""Zero-hydration raw JSON chat header, provider, and archetype extractor."""

import datetime
import json
from pathlib import Path
import re
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from .ArchetypeClassifier import ArchetypeClassifier
from mxy import qs  # ProviderSpec
from mxy.qs.takeout.gemini import model, store  # Chat, Turn, IntermediaryStore


class RawHeaderExtractor:
    """Extracts sortable chat catalog headers directly from raw JSON payloads."""

    NOT_YET_BUNDLED = "(not yet bundled)"
    SOURCE_FLAGS = {
        model.Turn.CAPTURE_GEMX_HARVEST: "H",
        model.Turn.CAPTURE_GEMX_LIVE: "L",
        model.Turn.CAPTURE_TAKEOUT: "T",
    }
    SPRINT_PATTERNS = (
        re.compile(r"#\s*Sprint\s+([A-Za-z0-9][A-Za-z0-9_.-]{0,79})\s*:", re.IGNORECASE),
        re.compile(r'"sprint_id"\s*:\s*"([A-Za-z0-9][A-Za-z0-9_.-]{0,79})"'),
        re.compile(r"sprint_id\s*:\s*'([A-Za-z0-9][A-Za-z0-9_.-]{0,79})'"),
        re.compile(r"^\s*-\s*Sprint:\s*([A-Za-z0-9][A-Za-z0-9_.-]{0,79})\b", re.MULTILINE),
    )

    @classmethod
    def matchSprintBlobs(
        cls,
        explicit_ids: Iterable[Optional[str]],
        title_str: str,
        text_blobs: Iterable[str],
    ) -> Optional[str]:
        """Match sprint_id across explicit fields, title, and early turn text."""
        for cand in explicit_ids:
            if cand and str(cand).strip():
                return str(cand).strip()
        for rx in cls.SPRINT_PATTERNS:
            m_title = rx.search(title_str)
            if m_title:
                return m_title.group(1)
        for blob in text_blobs:
            for rx in cls.SPRINT_PATTERNS:
                m_blob = rx.search(blob)
                if m_blob:
                    return m_blob.group(1)
        return None

    @classmethod
    def inferSprintId(cls, chat: Any) -> Optional[str]:
        """Infer canonical sprint_id from an in-memory Chat and early turns."""
        explicit_ids = [chat.sprint_id, *(t.sprint_id for t in chat.turns)]
        blobs = [md for t in chat.turns[ : 4] for md in (t.prompt.markdown, t.response.markdown)]
        return cls.matchSprintBlobs(explicit_ids, chat.title(), blobs)

    @classmethod
    def resolveArtifacts(
        cls,
        paths: Any,
        chat_id: str,
        digest_info: Optional[Tuple[str, List[int]]],
        transcript_info: Optional[Tuple[str, List[int]]],
    ) -> Tuple[Optional[Tuple[str, List[int]]], Optional[Tuple[str, List[int]]]]:
        """Resolve digest and transcript (rel_path, [mtime_ns, size]) tuples."""
        d_out = digest_info
        if d_out is None:
            b_dir = paths.bundles_dir()
            single = b_dir / f"chat_{chat_id}_digest.md"
            if single.is_file():
                st = single.stat()
                d_out = (paths.format_lexical_rel(single), [int(st.st_mtime_ns), int(st.st_size)])
            elif b_dir.is_dir():
                parts = sorted(b_dir.glob(f"chat_{chat_id}_digest_part*_of_*.md"))
                if parts:
                    st = parts[0].stat()
                    d_out = (paths.format_lexical_rel(parts[0]), [int(st.st_mtime_ns), int(st.st_size)])
        t_out = transcript_info
        if t_out is None:
            t_path = paths.chat_analysis_dir(chat_id) / "transcript.md"
            if t_path.is_file():
                st = t_path.stat()
                t_out = (paths.format_lexical_rel(t_path), [int(st.st_mtime_ns), int(st.st_size)])
        return d_out, t_out

    @staticmethod
    def readJsonMapping(path: Path) -> Optional[Dict[str, Any]]:
        """Read a JSON dict from path safely, returning None on error."""
        if not path.is_file():
            return None
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return None
        return dict(raw) if isinstance(raw, Mapping) else None

    @classmethod
    def extractRawProvider(
        cls, raw: Mapping[str, Any], turns_raw: Sequence[Mapping[str, Any]]
    ) -> str:
        """Resolve validated lowercase provider from raw chat or turn dicts."""
        spec = qs.ProviderSpec
        raw_prov = raw.get("provider")
        if raw_prov is not None and str(raw_prov).strip():
            return spec.normalize(str(raw_prov))
        url_prov = spec.inferFromUrl(str(raw.get("url") or ""))
        if url_prov is not None and url_prov != spec.DEFAULT_PROVIDER:
            return url_prov
        for turn_map in turns_raw:
            t_prov_raw = turn_map.get("provider")
            if t_prov_raw is not None and str(t_prov_raw).strip():
                t_prov = spec.normalize(str(t_prov_raw))
                if t_prov != spec.DEFAULT_PROVIDER:
                    return t_prov
            t_url_prov = spec.inferFromUrl(str(turn_map.get("details_url") or ""))
            if t_url_prov is not None and t_url_prov != spec.DEFAULT_PROVIDER:
                return t_url_prov
        return url_prov or spec.DEFAULT_PROVIDER

    @staticmethod
    def _mergeRawTurns(
        m_turns: Sequence[Mapping[str, Any]], i_turns: Sequence[Mapping[str, Any]]
    ) -> List[Mapping[str, Any]]:
        """Append non-duplicate intermediary raw turns onto mirror turns."""
        turn_cls = model.Turn
        seen_ids = {str(t.get("turn_id") or "") for t in m_turns if t.get("turn_id")}
        seen_slots = {
            (
                t.get("turn_index"),
                turn_cls.normPrompt(str((t.get("prompt") or {}).get("markdown") or ""))[ : 160],
            )
            for t in m_turns
        }
        extra = [
            t
            for t in i_turns
            if str(t.get("turn_id") or "") not in seen_ids
            and (
                t.get("turn_index"),
                turn_cls.normPrompt(str((t.get("prompt") or {}).get("markdown") or ""))[ : 160],
            )
            not in seen_slots
        ]
        if not extra:
            return list(m_turns)
        combined = [*m_turns, *extra]
        combined.sort(
            key=lambda t: (
                0 if float(t.get("timestamp_epoch") or 0.0) > 0.0 else 1,
                float(t.get("timestamp_epoch") or 0.0),
                str(t.get("timestamp_utc") or ""),
                int(t.get("turn_index") or 0),
            )
        )
        return combined

    @classmethod
    def loadRawPayload(
        cls,
        paths: Any,
        account: str,
        chat_id: str,
        i_sig: Sequence[int],
        m_sig: Sequence[int],
    ) -> Optional[Dict[str, Any]]:
        """Load and lightweight-merge raw chat JSON across both stores."""
        i_raw = (
            cls.readJsonMapping(store.IntermediaryStore(paths, account).chatPath(chat_id))
            if (i_sig and (i_sig[0] or i_sig[1]))
            else None
        )
        m_raw = (
            cls.readJsonMapping(paths.chat_mirrors_dir(account) / chat_id / "chat.json")
            if (m_sig and (m_sig[0] or m_sig[1]))
            else None
        )
        if m_raw is None or i_raw is None:
            return m_raw if m_raw is not None else i_raw

        spec = qs.ProviderSpec
        turn_cls = model.Turn
        merged = dict(m_raw)
        for key in ("title", "sprint_id", "parent_chat_id", "account_email", "gaia_user_id", "url_user_slot"):
            if not merged.get(key) and i_raw.get(key):
                merged[key] = i_raw[key]
        m_prov = spec.normalize(merged.get("provider")) if merged.get("provider") else spec.DEFAULT_PROVIDER
        i_prov = spec.normalize(i_raw.get("provider")) if i_raw.get("provider") else spec.DEFAULT_PROVIDER
        if m_prov == spec.DEFAULT_PROVIDER and i_prov != spec.DEFAULT_PROVIDER:
            merged["provider"] = i_prov
        if turn_cls.normSource(str(merged.get("capture_source") or "")) == turn_cls.CAPTURE_TAKEOUT:
            if i_raw.get("capture_source"):
                merged["capture_source"] = i_raw["capture_source"]
        snaps = (*(merged.get("snapshot_ids") or ()), *(i_raw.get("snapshot_ids") or ()))
        merged["snapshot_ids"] = sorted({str(s).strip() for s in snaps if str(s).strip()})
        m_turns = [t for t in (merged.get("turns") or ()) if isinstance(t, Mapping)]
        i_turns = [t for t in (i_raw.get("turns") or ()) if isinstance(t, Mapping)]
        merged["turns"] = cls._mergeRawTurns(m_turns, i_turns)
        return merged

    @classmethod
    def inferRawTitle(
        cls, raw: Mapping[str, Any], turns_raw: Sequence[Mapping[str, Any]]
    ) -> str:
        """Derive normalized chat title from raw metadata or Turn 1 prompt."""
        title_str = str(raw.get("title") or "").strip()
        if not title_str and turns_raw:
            p0 = turns_raw[0].get("prompt") if isinstance(turns_raw[0].get("prompt"), Mapping) else {}
            cleaned = model.Chat.LEADING_TAG_STRIP_RE.sub("", str(p0.get("markdown") or "")).strip()
            for raw_ln in cleaned.split("\n"):
                ln = raw_ln.strip().lstrip("#").strip()
                if ln:
                    title_str = (ln[ : 93].rstrip() + "...") if len(ln) > 96 else ln
                    break
            if not title_str:
                atts = [
                    str(a.get("logical_name") or a.get("resolved_filename") or a.get("display_name") or "").strip()
                    for a in (p0.get("attachments") or ())
                    if isinstance(a, Mapping)
                ]
                atts = [a for a in atts if a]
                title_str = f"Attachments: {', '.join(atts[ : 3])}"[ : 96] if atts else "Untitled Chat"
        return re.sub(r"\s+", " ", title_str).strip() or "(untitled)"

    @classmethod
    def _isRawDudOrWorker(cls, turns_raw: Sequence[Mapping[str, Any]]) -> Optional[str]:
        """Return dud or worker slug when early raw turn checks match."""
        arch = ArchetypeClassifier
        if not turns_raw:
            return arch.ARCHETYPE_DUD
        usable, tot_p, tot_r, has_emitted = 0, 0, 0, False
        for t in turns_raw:
            p_md = str((t.get("prompt") or {}).get("markdown") or "")
            r_dict = t.get("response") if isinstance(t.get("response"), Mapping) else {}
            p_c = model.Turn.stripStamps(p_md)
            r_c = model.Turn.stripStamps(str(r_dict.get("markdown") or ""))
            tot_p += len(p_c)
            tot_r += len(r_c)
            has_emitted = has_emitted or bool(r_dict.get("emitted_files"))
            if r_c and not arch.REFUSAL_OR_ABORT_RE.match(r_c):
                usable += 1
                if len(turns_raw) > 1:
                    break
        if usable == 0 or (len(turns_raw) == 1 and not has_emitted and tot_p < 32 and tot_r < 120):
            return arch.ARCHETYPE_DUD
        for t in turns_raw[ : 4]:
            p_dict = t.get("prompt") if isinstance(t.get("prompt"), Mapping) else {}
            r_dict = t.get("response") if isinstance(t.get("response"), Mapping) else {}
            p_txt, r_txt = str(p_dict.get("markdown") or ""), str(r_dict.get("markdown") or "")
            if arch.WORKER_MARKER_RE.search(p_txt) or arch.WORKER_MARKER_RE.search(r_txt):
                return arch.ARCHETYPE_WORKER
            for att in p_dict.get("attachments") or ():
                if isinstance(att, Mapping):
                    nm = str(att.get("logical_name") or att.get("resolved_filename") or att.get("display_name") or "").lower()
                    if nm.startswith(("transcripts_pack_", "summaries_pack_", "part01_of_")):
                        return arch.ARCHETYPE_WORKER
        return None

    @staticmethod
    def _hasRawRdSignal(turns_raw: Sequence[Mapping[str, Any]], title_str: str) -> bool:
        """Return True when title, files, attachments, or prose match R&D patterns."""
        arch = ArchetypeClassifier
        if arch.HCIP_DOMAIN_RE.search(title_str) or arch.WORKSPACE_RD_RE.search(title_str):
            return True
        ws_docs = ("agents.md", "sprints_backlog.md", "workspace_interface.md")
        for t in turns_raw:
            p_dict = t.get("prompt") if isinstance(t.get("prompt"), Mapping) else {}
            r_dict = t.get("response") if isinstance(t.get("response"), Mapping) else {}
            for ef in r_dict.get("emitted_files") or ():
                s_ef = str(ef)
                if s_ef.startswith(("hcip/", "hcip_sim/")) or arch.WORKSPACE_PATH_PREFIX_RE.match(s_ef):
                    return True
            for att in (*(p_dict.get("attachments") or ()), *(r_dict.get("media_attachments") or ())):
                if isinstance(att, Mapping):
                    low = str(att.get("logical_name") or att.get("display_name") or "").lower()
                    if low.startswith("hcip") or low in ws_docs or low.endswith("_bundle.txt"):
                        return True
            for blob in (str(p_dict.get("markdown") or ""), str(r_dict.get("markdown") or "")):
                if arch.HCIP_DOMAIN_RE.search(blob) or arch.WORKSPACE_RD_RE.search(blob):
                    return True
        return False

    @classmethod
    def classifyRawArch(
        cls, raw: Mapping[str, Any], turns_raw: Sequence[Mapping[str, Any]], title_str: str
    ) -> str:
        """Classify archetype ('rd', 'sprint', 'worker', 'dud', 'other') raw."""
        arch = ArchetypeClassifier
        early = cls._isRawDudOrWorker(turns_raw)
        if early is not None:
            return early
        if str(raw.get("sprint_id") or "").strip():
            return arch.ARCHETYPE_SPRINT
        for t in turns_raw:
            r_dict = t.get("response") if isinstance(t.get("response"), Mapping) else {}
            chs = {str(c).upper() for c in (r_dict.get("capture_channels") or ())}
            p_md = str((t.get("prompt") or {}).get("markdown") or "")
            if (
                str(t.get("sprint_id") or "").strip()
                or "SPRINT" in chs
                or "SPRINT_UPDATE" in chs
                or arch.SPRINT_PROMPT_RE.search(p_md)
            ):
                return arch.ARCHETYPE_SPRINT
        return arch.ARCHETYPE_RD if cls._hasRawRdSignal(turns_raw, title_str) else arch.ARCHETYPE_OTHER

    @staticmethod
    def summarizeRawTurns(
        turns_raw: Sequence[Mapping[str, Any]], base_snaps: Sequence[str]
    ) -> Dict[str, Any]:
        """Aggregate chars, attachments, tokens, snapshots, and emitted files."""
        emitted: List[str] = []
        seen_emitted: set = set()
        snaps: set = {str(s).strip() for s in (base_snaps or ()) if str(s).strip()}
        p_chars = r_chars = att_count = p_tok = t_tok = r_tok = tot_tok = 0
        for t in turns_raw:
            p_dict = t.get("prompt") if isinstance(t.get("prompt"), Mapping) else {}
            r_dict = t.get("response") if isinstance(t.get("response"), Mapping) else {}
            p_md = str(p_dict.get("markdown") or "").replace("\r\n", "\n")
            r_md = str(r_dict.get("markdown") or "").replace("\r\n", "\n")
            p_chars += int(p_dict["char_count"]) if p_dict.get("char_count") is not None else len(p_md)
            r_chars += int(r_dict["char_count"]) if r_dict.get("char_count") is not None else len(r_md)
            p_atts = p_dict.get("attachments") if isinstance(p_dict.get("attachments"), list) else []
            r_atts = r_dict.get("media_attachments") if isinstance(r_dict.get("media_attachments"), list) else []
            att_count += len(p_atts) + len(r_atts)
            p_tok += int(t.get("prompt_tokens") or 0)
            t_tok += int(t.get("thinking_tokens") or 0)
            r_tok += int(t.get("response_tokens") or 0)
            tot_tok += int(t.get("total_tokens") or 0)
            snaps.update(str(s).strip() for s in (t.get("snapshot_ids") or ()) if str(s).strip())
            for ef in r_dict.get("emitted_files") or ():
                s_ef = str(ef).strip()
                if s_ef and s_ef not in seen_emitted:
                    seen_emitted.add(s_ef)
                    emitted.append(s_ef)
        return {
            "prompt_chars": p_chars, "response_chars": r_chars, "attachment_count": att_count,
            "prompt_tokens": p_tok, "thinking_tokens": t_tok, "response_tokens": r_tok,
            "total_tokens": tot_tok, "emitted_files": emitted, "snapshot_ids": sorted(snaps),
        }

    @staticmethod
    def _resolveRawDates(
        turns_raw: Sequence[Mapping[str, Any]], sort_epoch: float
    ) -> Tuple[str, str]:
        """Resolve (first_date_ymd, date_ymd) from turn timestamps or mtime."""
        epoch_dates = [
            str(t.get("date_ymd") or "")
            for t in turns_raw
            if float(t.get("timestamp_epoch") or 0.0) > 0.0 and str(t.get("date_ymd") or "") not in ("", "0000-00-00")
        ]
        valid_dates = epoch_dates or [
            str(t.get("date_ymd") or "") for t in turns_raw if str(t.get("date_ymd") or "") not in ("", "0000-00-00")
        ]
        start_ymd = min(valid_dates) if valid_dates else (str(turns_raw[0].get("date_ymd") or "") if turns_raw else None)
        end_ymd = max(valid_dates) if valid_dates else (str(turns_raw[-1].get("date_ymd") or "") if turns_raw else None)
        if not end_ymd or end_ymd == "0000-00-00":
            end_ymd = (
                datetime.datetime.fromtimestamp(sort_epoch, tz=datetime.timezone.utc).strftime("%Y-%m-%d")
                if sort_epoch > 0.0
                else "0000-00-00"
            )
        first_ymd = start_ymd if (start_ymd and start_ymd != "0000-00-00") else end_ymd
        return first_ymd, end_ymd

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
        cid = str(raw.get("chat_id") or fallback_cid).strip() or fallback_cid
        turns_raw = [t for t in (raw.get("turns") or ()) if isinstance(t, Mapping)]
        prov = cls.extractRawProvider(raw, turns_raw)
        json_mtime = max(float(inter_mt), float(mirror_mt))
        turn_epoch = max((float(t.get("timestamp_epoch") or 0.0) for t in turns_raw), default=0.0)
        src = model.Turn.normSource(str(raw.get("capture_source") or model.Turn.CAPTURE_TAKEOUT))
        use_mtime = src != model.Turn.CAPTURE_TAKEOUT or mirror_mt > 0.0 or turn_epoch <= 0.0
        sort_epoch = max(turn_epoch, json_mtime) if use_mtime else turn_epoch
        first_ymd, end_ymd = cls._resolveRawDates(turns_raw, sort_epoch)
        last_iso = next(
            (str(t.get("timestamp_iso") or "") for t in reversed(turns_raw) if t.get("timestamp_iso")),
            str(raw.get("last_turn_at") or ""),
        )
        norm_title = cls.inferRawTitle(raw, turns_raw)
        explicit_sps = [str(raw.get("sprint_id") or ""), *(str(t.get("sprint_id") or "") for t in turns_raw)]
        blobs = [str((t.get(s) or {}).get("markdown") or "") for t in turns_raw[ : 4] for s in ("prompt", "response")]
        sprint_id = cls.matchSprintBlobs(explicit_sps, norm_title, blobs)
        d_info, t_info = cls.resolveArtifacts(paths, cid, digest_info, transcript_info)
        d_rel = d_info[0] if d_info is not None else None
        t_rel = t_info[0] if t_info is not None else None
        return {
            "chat_id": cid, "id8": cid[ : 8], "shorthand": f"@chat:{cid}",
            "account": account, "provider": prov, "capture_source": src,
            "source_code": cls.SOURCE_FLAGS.get(src, "?"),
            "archetype": cls.classifyRawArch(raw, turns_raw, norm_title),
            "sprint_id": sprint_id, "turn_count": len(turns_raw),
            "first_date_ymd": first_ymd, "date_ymd": end_ymd, "last_turn_at": last_iso,
            "json_mtime": round(json_mtime, 3), "sort_epoch": round(sort_epoch, 3),
            "digest_path": d_rel if d_rel is not None else cls.NOT_YET_BUNDLED,
            "is_bundled": d_rel is not None, "transcript_path": t_rel,
            "has_transcript": t_rel is not None,
            "has_artifact": (d_rel is not None) or (t_rel is not None),
            "title": norm_title,
            **cls.summarizeRawTurns(turns_raw, raw.get("snapshot_ids") or ()),
            "_digest_sig": d_info[1] if d_info is not None else [0, 0],
            "_transcript_sig": t_info[1] if t_info is not None else [0, 0],
        }

    @staticmethod
    def chatToRawView(chat: Any) -> Dict[str, Any]:
        """Project an in-memory Chat into a zero-copy raw header view."""
        turns_view = [
            {
                "provider": t.provider, "sprint_id": t.sprint_id,
                "timestamp_epoch": float(t.timestamp_epoch or 0.0),
                "timestamp_iso": t.timestamp_iso or "", "date_ymd": t.date_ymd or "",
                "prompt_tokens": int(t.prompt_tokens or 0),
                "thinking_tokens": int(t.thinking_tokens or 0),
                "response_tokens": int(t.response_tokens or 0),
                "total_tokens": int(t.total_tokens or 0),
                "snapshot_ids": list(t.snapshot_ids or ()),
                "prompt": {
                    "markdown": t.prompt.markdown, "char_count": len(t.prompt.markdown),
                    "attachments": [
                        {
                            "logical_name": getattr(a, "logical_name", "") or "",
                            "resolved_filename": getattr(a, "resolved_filename", "") or "",
                            "display_name": getattr(a, "display_name", "") or "",
                        }
                        for a in t.prompt.attachments
                    ],
                },
                "response": {
                    "markdown": t.response.markdown, "char_count": len(t.response.markdown),
                    "emitted_files": list(getattr(t.response, "emitted_files", ()) or ()),
                    "capture_channels": list(getattr(t.response, "capture_channels", ()) or ()),
                    "media_attachments": [
                        {
                            "logical_name": getattr(a, "logical_name", "") or "",
                            "display_name": getattr(a, "display_name", "") or "",
                        }
                        for a in t.response.media_attachments
                    ],
                },
            }
            for t in chat.turns
        ]
        return {
            "chat_id": chat.chat_id, "provider": chat.provider, "url": chat.url,
            "title": str(chat.title() or ""), "capture_source": chat.capture_source,
            "sprint_id": chat.sprint_id,
            "snapshot_ids": list(getattr(chat, "snapshot_ids", ()) or ()),
            "last_turn_at": chat.lastTurnAt() or "", "turns": turns_view,
        }

    # Legacy snake_case 1-line compatibility aliases.
    match_sprint_blobs = matchSprintBlobs
    infer_sprint_id = inferSprintId
    resolve_chat_artifacts = resolveArtifacts
    resolve_artifacts = resolveArtifacts
    read_json_mapping = readJsonMapping
    extract_raw_provider = extractRawProvider
    load_raw_chat_payload = loadRawPayload
    load_raw_payload = loadRawPayload
    infer_raw_title = inferRawTitle
    classify_raw_archetype = classifyRawArch
    classify_raw_arch = classifyRawArch
    summarize_raw_turns = summarizeRawTurns
    build_header_from_raw = buildHeaderFromRaw
    chat_to_raw_view = chatToRawView
    _resolve_raw_dates = _resolveRawDates
