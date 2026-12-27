"""Fast regex search across transcripts, mirror turns, thoughts, and sidecars."""

import json
from pathlib import Path
import re
from typing import Any, Dict, List, Mapping, Match, Optional, Pattern, Sequence, Tuple

from .ArchetypeClassifier import ArchetypeClassifier
from .ChatSelector import ChatSelector
from .HeaderCache import HeaderCache
from mxy.qs.takeout.gemini import digest, model, store  # DigestBundler, Response, Turn, IntermediaryStore


class ChatSearcher:
    """Searches archived chats by regex and resolves 1-based grep locations."""

    VALID_ROLES = ("all", "user", "assistant")
    VALID_ARCHETYPES = ("rd", "sprint", "worker", "dud", "other")
    TURN_HDR_RE = re.compile(r"^##\s+Turn\s+#(\d+)\b(?:.*?(\d{4}-\d{2}-\d{2}))?")
    USER_HDR_RE = re.compile(r"^###\s+User\s+Prompt\b", re.IGNORECASE)
    ASST_HDR_RE = re.compile(r"^###\s+Assistant\s+Response\b", re.IGNORECASE)
    META_ARCH_RE = re.compile(r"\*\*Archetype:\*\*\s*([a-z_]+)", re.IGNORECASE)
    OPEN_WRAP_RE = re.compile(r"^(\x60{6,})markdown\s*$")
    PART_SUMMARY_RE = re.compile(r"^summary_part_\d+_of_\d+\.md$", re.IGNORECASE)
    PART_ANALYSIS_RE = re.compile(r"^analysis_part_\d+_of_\d+\.md$", re.IGNORECASE)

    @classmethod
    def compileQuery(cls, pattern: str, ignore_case: bool = False) -> Pattern[str]:
        """Compile a non-empty regex pattern with optional IGNORECASE."""
        raw = str(pattern or "")
        if not raw:
            raise ValueError("Search pattern must be non-empty.")
        return re.compile(raw, re.IGNORECASE if ignore_case else 0)

    @classmethod
    def matchesHeader(cls, hdr: Mapping[str, Any], rx: Pattern[str]) -> bool:
        """Match warm cached header metadata fields in O(1)."""
        fields = (
            hdr.get("chat_id"),
            hdr.get("shorthand"),
            hdr.get("sprint_id"),
            hdr.get("title"),
        )
        if any(val and rx.search(str(val)) for val in fields):
            return True
        return any(rx.search(str(ef)) for ef in (hdr.get("emitted_files") or ()) if ef)

    @staticmethod
    def _matchesMirrorTurns(mirror_dir: Path, rx: Pattern[str]) -> Tuple[bool, bool]:
        """Scan mirror turns/*/*.md files; return (matched, saw_md)."""
        turns_root = mirror_dir / "turns"
        if not turns_root.is_dir():
            return False, False
        saw_md = False
        for t_dir in sorted(turns_root.iterdir(), key=lambda p: p.name):
            if not (t_dir.is_dir() and t_dir.name.isdigit()):
                continue
            for name in ("prompt.md", "response.md", "thinking.md"):
                f_path = t_dir / name
                if f_path.is_file():
                    saw_md = True
                    if rx.search(f_path.read_text(encoding="utf-8", errors="replace")):
                        return True, True
        return False, saw_md

    @staticmethod
    def _matchesTurnDict(
        turn: Mapping[str, Any], rx: Pattern[str], attachments_only: bool = False
    ) -> bool:
        """Return True when rx matches raw turn dict strings or files."""
        p_obj, r_obj = turn.get("prompt"), turn.get("response")
        if not attachments_only:
            blobs = (
                p_obj.get("markdown") if isinstance(p_obj, Mapping) else p_obj,
                turn.get("prompt_markdown"),
                r_obj.get("markdown") if isinstance(r_obj, Mapping) else r_obj,
                turn.get("response_markdown"),
                turn.get("thinking_markdown"),
                turn.get("sprint_id"),
            )
            if any(isinstance(v, str) and v and rx.search(v) for v in blobs):
                return True
        if isinstance(r_obj, Mapping) and any(
            ef and rx.search(str(ef)) for ef in (r_obj.get("emitted_files") or ())
        ):
            return True
        groups = (
            p_obj.get("attachments") if isinstance(p_obj, Mapping) else None,
            r_obj.get("media_attachments") if isinstance(r_obj, Mapping) else None,
            turn.get("attachments"),
        )
        for grp in groups:
            for att in grp or ():
                if isinstance(att, Mapping):
                    lbl = att.get("logical_name") or att.get("display_name") or att.get("href")
                    if isinstance(lbl, str) and lbl and rx.search(lbl):
                        return True
        return False

    @classmethod
    def _matchesRawJson(
        cls, json_path: Path, rx: Pattern[str], attachments_only: bool = False
    ) -> bool:
        """Scan raw chat JSON string fields without hydrating Turn models."""
        if not json_path.is_file():
            return False
        try:
            raw = json.loads(json_path.read_text(encoding="utf-8", errors="replace"))
        except (OSError, ValueError, TypeError):
            return False
        if not isinstance(raw, Mapping):
            return False
        if not attachments_only and any(
            isinstance(raw.get(k), str) and raw[k] and rx.search(raw[k])
            for k in ("chat_id", "sprint_id", "title")
        ):
            return True
        return any(
            isinstance(t, Mapping) and cls._matchesTurnDict(t, rx, attachments_only)
            for t in (raw.get("turns") or ())
        )

    @classmethod
    def matchesChat(cls, paths: Any, hdr: Mapping[str, Any], rx: Pattern[str]) -> bool:
        """Match warm header fields or raw turn files without hydration."""
        if cls.matchesHeader(hdr, rx):
            return True
        acct, cid = str(hdr.get("account") or ""), str(hdr.get("chat_id") or "")
        if not cid:
            return False
        t_path = paths.chat_analysis_dir(cid) / "transcript.md"
        if t_path.is_file() and rx.search(
            t_path.read_text(encoding="utf-8", errors="replace")
        ):
            return True
        if not acct:
            return False
        m_dir = paths.chat_mirrors_dir(acct) / cid
        hit_md, saw_md = cls._matchesMirrorTurns(m_dir, rx)
        if hit_md:
            return True
        if (not saw_md or int(hdr.get("attachment_count") or 0) > 0) and cls._matchesRawJson(
            m_dir / "chat.json", rx, attachments_only=saw_md
        ):
            return True
        return cls._matchesRawJson(store.IntermediaryStore(paths, acct).chatPath(cid), rx)

    @classmethod
    def extractSnippet(
        cls, line_text: str, match: Match[str], max_chars: int = 48
    ) -> str:
        """Build a single-line snippet centered around match within max_chars."""
        cap = max(12, int(max_chars))
        raw = str(line_text or "").replace("\t", " ").strip()
        if len(raw) <= cap:
            return re.sub(r"\s+", " ", raw)
        lead_trim = len(str(line_text or "")) - len(str(line_text or "").lstrip())
        m_start = max(0, match.start() - lead_trim)
        m_end = max(m_start + 1, match.end() - lead_trim)
        mid = (m_start + m_end) // 2
        half = max(4, (cap - 6) // 2)
        win_s = max(0, min(mid - half, len(raw) - (cap - 3)))
        win_e = min(len(raw), win_s + (cap - (6 if win_s > 0 else 3)))
        chunk = re.sub(r"\s+", " ", raw[win_s : win_e].strip())
        if win_s > 0:
            chunk = "..." + chunk
        if win_e < len(raw):
            chunk = chunk.rstrip() + "..."
        return chunk[ : cap]

    @classmethod
    def _buildHit(
        cls, header: Mapping[str, Any], rel_path: str, line_no: int,
        turn_index: int, role: str, date_ymd: str, raw_line: str, match: Match[str],
    ) -> Dict[str, Any]:
        """Construct a canonical search match dictionary."""
        cid = str(header["chat_id"])
        return {
            "path": rel_path, "line": int(line_no), "chat_id": cid, "id8": cid[ : 8],
            "account": str(header.get("account") or ""),
            "date_ymd": date_ymd or str(header.get("date_ymd") or "0000-00-00"),
            "turn_index": int(turn_index), "role": role,
            "raw_line": re.sub(r"\s+", " ", raw_line.strip()),
            "match_text": match.group(0),
            "snippet": cls.extractSnippet(raw_line, match, max_chars=72),
        }

    @classmethod
    def scanTranscriptFile(
        cls,
        transcript_path: Path,
        rel_path: str,
        header: Mapping[str, Any],
        rx: Pattern[str],
        role_filter: str = "all",
        archetype_filter: Optional[str] = None,
        limit: Optional[int] = None,
    ) -> Tuple[List[Dict[str, Any]], Optional[str]]:
        """Scan 6-tick transcript.md for 1-based line matches and archetype."""
        text = transcript_path.read_text(encoding="utf-8", errors="replace")
        parsed_arch: Optional[str] = None
        hits: List[Dict[str, Any]] = []
        cur_turn = 0
        cur_ymd = str(header.get("date_ymd") or "0000-00-00")
        cur_role = ""
        fence_ticks = 0
        tick_set = {"\x60"}

        for line_no, raw_ln in enumerate(text.splitlines(), start=1):
            if cur_turn == 0 and parsed_arch is None:
                m_arch = cls.META_ARCH_RE.search(raw_ln)
                if m_arch:
                    parsed_arch = m_arch.group(1).lower()
                    if archetype_filter and parsed_arch != archetype_filter:
                        return [], parsed_arch
            if fence_ticks > 0:
                stripped = raw_ln.rstrip()
                if len(stripped) == fence_ticks and set(stripped) == tick_set:
                    fence_ticks = 0
                    cur_role = ""
                    continue
                if role_filter in ("all", cur_role):
                    m_hit = rx.search(raw_ln)
                    if m_hit:
                        hits.append(
                            cls._buildHit(
                                header, rel_path, line_no, cur_turn, cur_role, cur_ymd, raw_ln, m_hit
                            )
                        )
                        if limit is not None and len(hits) >= limit:
                            break
                continue
            m_turn = cls.TURN_HDR_RE.match(raw_ln)
            if m_turn:
                cur_turn = int(m_turn.group(1))
                if m_turn.group(2):
                    cur_ymd = m_turn.group(2)
                cur_role = ""
                continue
            if cls.USER_HDR_RE.match(raw_ln):
                cur_role = "user"
            elif cls.ASST_HDR_RE.match(raw_ln):
                cur_role = "assistant"
            elif cur_role:
                m_wrap = cls.OPEN_WRAP_RE.match(raw_ln.rstrip())
                if m_wrap:
                    fence_ticks = len(m_wrap.group(1))
        return hits, parsed_arch

    @classmethod
    def _scanPlainFile(
        cls, file_path: Path, rel_path: str, header: Mapping[str, Any],
        rx: Pattern[str], turn_index: int, role: str, date_ymd: str,
        strip_stamps: bool = False, limit: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """Scan a Markdown file with 1-based line numbers and stamp skipping."""
        if not file_path.is_file():
            return []
        hits: List[Dict[str, Any]] = []
        lines = file_path.read_text(encoding="utf-8", errors="replace").splitlines()
        for line_no, raw_ln in enumerate(lines, start=1):
            if strip_stamps and (
                model.Turn.PROTOCOL_LINE_RE.match(raw_ln)
                or model.Response.TELEMETRY_LINE_RE.match(raw_ln)
                or (line_no == 1 and model.Turn.LEADING_GEAR_RE.fullmatch(raw_ln))
            ):
                continue
            m_hit = rx.search(raw_ln)
            if m_hit:
                hits.append(cls._buildHit(header, rel_path, line_no, turn_index, role, date_ymd, raw_ln, m_hit))
                if limit is not None and len(hits) >= limit:
                    break
        return hits

    @classmethod
    def _scanJsonFallback(
        cls,
        paths: Any,
        header: Mapping[str, Any],
        rx: Pattern[str],
        role_filter: str,
        need_prose: bool,
        need_thoughts: bool,
        hits: List[Dict[str, Any]],
        limit: Optional[int],
    ) -> List[Dict[str, Any]]:
        """Scan hydrated chat.json turn bodies when mirror files are absent."""
        acct, cid = str(header["account"]), str(header["chat_id"])
        chat = HeaderCache.hydrateChat(paths, acct, cid)
        if chat is None:
            return hits
        m_json = paths.chat_mirrors_dir(acct) / cid / "chat.json"
        j_path = m_json if m_json.is_file() else store.IntermediaryStore(paths, acct).chatPath(cid)
        j_rel = paths.format_lexical_rel(j_path)
        j_lines = (
            j_path.read_text(encoding="utf-8", errors="replace").splitlines()
            if j_path.is_file()
            else []
        )
        for pos, turn in enumerate(chat.turns, start=1):
            t_idx = turn.turn_index if turn.turn_index is not None else pos
            t_ymd = turn.date_ymd or str(header.get("date_ymd") or "0000-00-00")
            blobs: List[Tuple[str, str]] = []
            if need_prose and role_filter in ("all", "user"):
                blobs.append(("user", model.Turn.stripStamps(turn.prompt.markdown)))
            if need_prose and role_filter in ("all", "assistant"):
                blobs.append(("assistant", model.Turn.stripStamps(turn.response.markdown)))
            if need_thoughts and turn.thinking_markdown:
                blobs.append(("thought", turn.thinking_markdown))
            for r_lbl, body in blobs:
                for raw_ln in body.splitlines():
                    m_hit = rx.search(raw_ln)
                    if not m_hit:
                        continue
                    needle = m_hit.group(0)
                    j_ln = next((i for i, jl in enumerate(j_lines, start=1) if needle in jl), 1)
                    hits.append(
                        cls._buildHit(header, j_rel, j_ln, t_idx, r_lbl, t_ymd, raw_ln, m_hit)
                    )
                    if limit is not None and len(hits) >= limit:
                        return hits
        return hits

    @classmethod
    def scanChatFallback(
        cls, paths: Any, header: Mapping[str, Any], rx: Pattern[str],
        role_filter: str = "all", include_prose: bool = True,
        include_thoughts: bool = False, limit: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """Scan mirror turn files or hydrated JSON for prose and thoughts."""
        acct, cid = str(header["account"]), str(header["chat_id"])
        hits: List[Dict[str, Any]] = []
        turns_root = paths.chat_mirrors_dir(acct) / cid / "turns"
        used_prose = used_thoughts = False
        if turns_root.is_dir():
            t_dirs = sorted(p for p in turns_root.iterdir() if p.is_dir() and p.name.isdigit())
            for t_dir in t_dirs:
                t_idx = int(t_dir.name)
                specs: List[Tuple[str, Path, bool]] = []
                if include_prose and role_filter in ("all", "user"):
                    specs.append(("user", t_dir / "prompt.md", True))
                if include_prose and role_filter in ("all", "assistant"):
                    specs.append(("assistant", t_dir / "response.md", True))
                if include_thoughts and role_filter in ("all", "assistant"):
                    specs.append(("thought", t_dir / "thinking.md", False))
                for r_lbl, f_path, do_strip in specs:
                    if not f_path.is_file():
                        continue
                    if r_lbl in ("user", "assistant"):
                        used_prose = True
                    else:
                        used_thoughts = True
                    rem = (limit - len(hits)) if limit is not None else None
                    if rem is not None and rem <= 0:
                        return hits
                    ymd = str(header.get("date_ymd") or "")
                    hits.extend(cls._scanPlainFile(f_path, paths.format_lexical_rel(f_path), header, rx, t_idx, r_lbl, ymd, do_strip, rem))
        need_prose = include_prose and not used_prose
        need_thoughts = include_thoughts and role_filter in ("all", "assistant") and not used_thoughts
        if not (need_prose or need_thoughts):
            return hits
        return cls._scanJsonFallback(paths, header, rx, role_filter, need_prose, need_thoughts, hits, limit)

    @staticmethod
    def _collectLayerSidecarTargets(
        a_dir: Path, role_label: str, main_name: str, part_rx: Pattern[str]
    ) -> List[Tuple[str, Path]]:
        """Select primary sidecar Markdown file or sorted multi-part fallbacks."""
        main_p = a_dir / main_name
        if not main_p.is_symlink() and main_p.is_file():
            return [(role_label, main_p)]
        return [
            (role_label, p)
            for p in sorted(a_dir.iterdir(), key=lambda x: x.name)
            if part_rx.match(p.name) and not p.is_symlink() and p.is_file()
        ]

    @classmethod
    def scanSidecars(
        cls, paths: Any, header: Mapping[str, Any], rx: Pattern[str],
        include_summaries: bool = False, include_details: bool = False,
        limit: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """Scan summary.md, analysis.md, and details sidecars with 1-based lines."""
        a_dir = paths.chat_analysis_dir(str(header["chat_id"]))
        if not a_dir.is_dir():
            return []
        targets: List[Tuple[str, Path]] = []
        if include_summaries:
            targets.extend(cls._collectLayerSidecarTargets(a_dir, "summary", "summary.md", cls.PART_SUMMARY_RE))
            targets.extend(cls._collectLayerSidecarTargets(a_dir, "analysis", "analysis.md", cls.PART_ANALYSIS_RE))
        if include_details:
            d_main = a_dir / "details.md"
            if not d_main.is_symlink() and d_main.is_file():
                targets.append(("details", d_main))
            for pat in ("details_v*.md", "actions_v*.md"):
                targets.extend(("details", p) for p in sorted(a_dir.glob(pat)) if not p.is_symlink() and p.is_file())
        hits: List[Dict[str, Any]] = []
        ymd = str(header.get("date_ymd") or "0000-00-00")
        for r_lbl, f_path in targets:
            rem = (limit - len(hits)) if limit is not None else None
            if rem is not None and rem <= 0:
                break
            hits.extend(cls._scanPlainFile(f_path, paths.format_lexical_rel(f_path), header, rx, 0, r_lbl, ymd, limit=rem))
        return hits

    @classmethod
    def _searchHeader(
        cls,
        paths: Any,
        hdr: Mapping[str, Any],
        rx: Pattern[str],
        eff_role: str,
        raw_role: Optional[str],
        eff_arch: Optional[str],
        include_thoughts: bool,
        include_summaries: bool,
        include_details: bool,
        limit: Optional[int],
    ) -> Optional[List[Dict[str, Any]]]:
        """Scan one chat header across transcript, fallback, and sidecars."""
        cid = str(hdr["chat_id"])
        t_path = paths.chat_analysis_dir(cid) / "transcript.md"
        has_t = t_path.is_file()
        chat_arch: Optional[str] = None
        hits: List[Dict[str, Any]] = []
        if has_t:
            t_rel = hdr.get("transcript_path") or paths.format_lexical_rel(t_path)
            hits, chat_arch = cls.scanTranscriptFile(
                t_path, t_rel, hdr, rx, role_filter=eff_role, archetype_filter=eff_arch, limit=limit
            )
        if eff_arch and chat_arch is None:
            hydrated = HeaderCache.hydrateChat(paths, str(hdr["account"]), cid)
            chat_arch = ArchetypeClassifier.classifyArchetype(hydrated) if hydrated else None
        if eff_arch and chat_arch != eff_arch:
            return None
        rem = (limit - len(hits)) if limit is not None else None
        if (rem is None or rem > 0) and (not has_t or include_thoughts):
            hits.extend(
                cls.scanChatFallback(
                    paths, hdr, rx, role_filter=eff_role,
                    include_prose=(not has_t), include_thoughts=include_thoughts, limit=rem,
                )
            )
        rem = (limit - len(hits)) if limit is not None else None
        if (rem is None or rem > 0) and (include_summaries or include_details) and raw_role is None:
            hits.extend(
                cls.scanSidecars(
                    paths, hdr, rx,
                    include_summaries=include_summaries, include_details=include_details, limit=rem,
                )
            )
        return hits[ : limit] if limit is not None else hits

    @staticmethod
    def _headerInBounds(
        hdr: Mapping[str, Any],
        wanted: set[str],
        norm_since: Optional[str],
        norm_until: Optional[str],
    ) -> bool:
        """Return True if header matches selector prefixes and date bounds."""
        cid = str(hdr["chat_id"])
        if wanted and not any(cid == w or cid.startswith(w) for w in wanted):
            return False
        f_ymd = str(hdr.get("first_date_ymd") or hdr.get("date_ymd") or "0000-00-00")
        l_ymd = str(hdr.get("date_ymd") or "0000-00-00")
        if norm_since and l_ymd != "0000-00-00" and l_ymd < norm_since:
            return False
        if norm_until and f_ymd != "0000-00-00" and f_ymd > norm_until:
            return False
        return True

    @classmethod
    def search(
        cls,
        paths: Any,
        pattern: str,
        ignore_case: bool = False,
        account: Optional[str] = None,
        chat_ids: Optional[Sequence[str]] = None,
        role: Optional[str] = None,
        archetype: Optional[str] = None,
        since_ymd: Optional[str] = None,
        until_ymd: Optional[str] = None,
        include_thoughts: bool = False,
        include_summaries: bool = False,
        include_details: bool = False,
        max_matches: int = 100,
    ) -> Dict[str, Any]:
        """Search archived chats newest-first and return 1-based line hits."""
        rx = cls.compileQuery(pattern, ignore_case=ignore_case)
        eff_role = str(role or "all").strip().lower()
        if eff_role not in cls.VALID_ROLES:
            raise ValueError(f"Invalid role {role!r}; expected {cls.VALID_ROLES}.")
        eff_arch = str(archetype).strip().lower() if archetype else None
        if eff_arch and eff_arch not in cls.VALID_ARCHETYPES:
            raise ValueError(f"Invalid archetype {archetype!r}; expected {cls.VALID_ARCHETYPES}.")
        norm_since = digest.DigestBundler.normYmdBound(since_ymd)
        norm_until = digest.DigestBundler.normYmdBound(until_ymd)
        cap = max(1, int(max_matches)) if max_matches is not None and int(max_matches) > 0 else None
        accounts = ChatSelector.discoverAccounts(paths, account=account)
        headers = HeaderCache.loadHeaders(paths, accounts, dedup_cross_account=(account is None))
        wanted = set(
            ChatSelector.resolveIds(paths, chat_ids, headers=headers, strict=False)
        ) | {ChatSelector.normSelector(c) for c in (chat_ids or ()) if c}
        headers.sort(
            key=lambda h: (h["sort_epoch"], h["json_mtime"], h["last_turn_at"], h["chat_id"]),
            reverse=True,
        )
        matches: List[Dict[str, Any]] = []
        scanned_chats = 0
        for hdr in headers:
            if not cls._headerInBounds(hdr, wanted, norm_since, norm_until):
                continue
            rem = (cap - len(matches)) if cap is not None else None
            if rem is not None and rem <= 0:
                break
            chat_hits = cls._searchHeader(
                paths, hdr, rx, eff_role, role, eff_arch,
                include_thoughts, include_summaries, include_details, rem,
            )
            if chat_hits is None:
                continue
            scanned_chats += 1
            matches.extend(chat_hits)
            if cap is not None and len(matches) >= cap:
                matches = matches[ : cap]
                break
        return {
            "pattern": pattern, "ignore_case": bool(ignore_case),
            "scanned_chats": scanned_chats, "match_count": len(matches), "matches": matches,
        }

    @classmethod
    def formatGrepLines(cls, result: Mapping[str, Any], max_cols: int = 80) -> str:
        """Render Emacs grep-mode 'path:line: [YYYY-MM-DD id8#Tk role] snip'."""
        matches = list(result.get("matches") or ())
        if not matches:
            return ""
        rx = cls.compileQuery(str(result.get("pattern") or "."), ignore_case=bool(result.get("ignore_case")))
        lines: List[str] = []
        for m in matches:
            prefix = f"{m['path']}:{m['line']}: [{m['date_ymd']} {m['id8']}#T{m['turn_index']} {m['role']}] "
            avail = max(24, int(max_cols) - len(prefix))
            raw_ln = str(m.get("raw_line") or "")
            m_obj = rx.search(raw_ln)
            snip = cls.extractSnippet(raw_ln, m_obj, max_chars=avail) if m_obj else str(m.get("snippet") or "")[ : avail]
            lines.append((prefix + snip).rstrip())
        return "\n".join(lines)

    @classmethod
    def formatCompactLines(cls, result: Mapping[str, Any], max_cols: int = 80) -> str:
        """Render <=80-col compact '[YYYY-MM-DD id8#Tk role Lline] snippet'."""
        matches = list(result.get("matches") or ())
        if not matches:
            return ""
        cap = max(40, int(max_cols))
        rx = cls.compileQuery(str(result.get("pattern") or "."), ignore_case=bool(result.get("ignore_case")))
        lines: List[str] = []
        for m in matches:
            prefix = f"[{m['date_ymd']} {m['id8']}#T{m['turn_index']} {m['role']} L{m['line']}] "
            avail = max(12, cap - len(prefix))
            raw_ln = str(m.get("raw_line") or "")
            m_obj = rx.search(raw_ln)
            snip = cls.extractSnippet(raw_ln, m_obj, max_chars=avail) if m_obj else str(m.get("snippet") or "")[ : avail]
            lines.append((prefix + snip)[ : cap].rstrip())
        return "\n".join(lines)

    # Legacy snake_case 1-line compatibility aliases.
    compile_query = compileQuery
    matches_header = matchesHeader
    matches_chat = matchesChat
    extract_snippet = extractSnippet
    scan_transcript_file = scanTranscriptFile
    scan_chat_fallback = scanChatFallback
    scan_analysis_sidecars = scanSidecars
    scan_sidecars = scanSidecars
    format_grep_lines = formatGrepLines
    format_compact_lines = formatCompactLines
    _build_hit = _buildHit
    _scan_plain_file = _scanPlainFile
    _search_single_header = _searchHeader
