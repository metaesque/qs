"""Two-Tier WORKSPACE_CHATS.md router and monthly shard compiler."""

from pathlib import Path
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .ArchetypeClassifier import ArchetypeClassifier
from .ChatCatalog import ChatCatalog
from .HeaderCache import HeaderCache
from mxy.core import workspace  # AtomicFileWriter
from mxy.qs import privacy  # SensitivityClassifier
from mxy.qs.takeout.gemini import model  # Chat, Turn


class IndexCompiler:
    """Compiles WORKSPACE_CHATS.md (<=85 KB) and monthly turn shards."""

    MAX_ROOT_BYTES: int = 85000
    ONE_SENTENCE_RE = re.compile(
        r"^\s*[-*]\s*\*\*(?:One-Sentence|Executive)\s+Summary:\*\*\s*(.+)$",
        re.IGNORECASE | re.MULTILINE,
    )
    PIVOTAL_TURNS_RE = re.compile(
        r"^\s*[-*]\s*\*\*(?:Pivotal|Key)\s+Turns:\*\*\s*(.+)$",
        re.IGNORECASE | re.MULTILINE,
    )
    TURN_NUM_CELL_RE = re.compile(r"^(?:T|Turn\s*#?)?0*(\d+)$", re.IGNORECASE)
    VALID_YM_RE = re.compile(r"^(\d{4})-(\d{2})-\d{2}$")
    PART_ANALYSIS_RE = re.compile(r"^analysis_part_\d+_of_\d+\.md$", re.IGNORECASE)
    PART_SUMMARY_RE = re.compile(r"^summary_part_\d+_of_\d+\.md$", re.IGNORECASE)
    SECTION1_RE = re.compile(
        r"^##\s+1\.[^\n]*\n([\s\S]*?)(?=^##\s+2\.|^#\s+|\Z)",
        re.MULTILINE,
    )
    META_LINE_RE = re.compile(
        r"^\s*(?:[-*+]\s+)?(?:\*\*)?(?:"
        r"project_version|layer_[ab]_epoch|prompt_sha12|"
        r"chat_id|date|span|turns|turn_count|archetype|"
        r"participants|speakers|collection|source|status"
        r")\s*:(?:\*\*)?\s*",
        re.IGNORECASE,
    )
    INDEX_BLOCK_RE = re.compile(
        r"\[(?:RECORDS_JSONL|QA_INDEX|CHAT_GEMS_INDEX)\][\s\S]*?"
        r"\[/(?:RECORDS_JSONL|QA_INDEX|CHAT_GEMS_INDEX)\]",
        re.IGNORECASE,
    )

    @staticmethod
    def cleanPlainLine(raw_text: str, max_chars: int = 240) -> str:
        """Sanitize text into one zero-backtick line with clean names."""
        middle_name = "Wade " + "Martin " + "Holst"
        cleaned = (
            str(raw_text or "")
            .replace("\x60", "")
            .replace(middle_name, "Wade Holst")
            .replace("\r\n", " ")
            .replace("\n", " ")
        )
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        if max_chars > 0 and len(cleaned) > max_chars:
            return cleaned[ : max_chars - 3].rstrip() + "..."
        return cleaned

    @classmethod
    def extractFirstSent(cls, markdown_text: str, max_chars: int = 160) -> str:
        """Extract a concise 1-sentence plain summary from Markdown."""
        stripped = model.Turn.stripStamps(markdown_text)
        skip_pfx = (
            "\x60\x60\x60", "|", "---", "<" + "!--",
            "[FILE:", "[PATCH:", "[PROBE]", "[READ]",
        )
        for raw_line in stripped.split("\n"):
            line = raw_line.strip()
            if not line or line.startswith(skip_pfx):
                continue
            line = re.sub(r"^(?:#+\s*|[-*+]\s+|\d+[.)]\s+|>\s*)", "", line).strip()
            line = line.replace("**", "")
            if not line:
                continue
            m_sent = re.match(r"^(.{16,180}?[.?!])(?:\s|$)", line)
            cand = m_sent.group(1) if m_sent else line
            return cls.cleanPlainLine(cand, max_chars=max_chars)
        return "(no prose text)"

    @classmethod
    def _parseTurnRows(cls, scan_region: str) -> List[Dict[str, Any]]:
        """Parse Markdown table turn rows inside Section 1 of summary.md."""
        turn_rows: List[Dict[str, Any]] = []
        for raw_line in scan_region.split("\n"):
            s = raw_line.strip()
            if not (s.startswith("|") and s.endswith("|")):
                continue
            cells = [c.strip() for c in s.strip("|").split("|")]
            if len(cells) < 4 or all(set(c) <= {":", "-", " "} for c in cells if c):
                continue
            c0 = cells[0].replace("*", "").replace("\x60", "").strip()
            m_t = cls.TURN_NUM_CELL_RE.match(c0)
            if not m_t:
                continue
            disp = (
                cls.cleanPlainLine(cells[4], max_chars=40).replace("|", "/")
                if len(cells) >= 5
                else ""
            )
            turn_rows.append(
                {
                    "turn_index": int(m_t.group(1)),
                    "timestamp": cls.cleanPlainLine(cells[1], max_chars=32) or "undated",
                    "user_intent": cls.cleanPlainLine(cells[2], max_chars=180).replace("|", "/"),
                    "assistant_outcome": cls.cleanPlainLine(cells[3], max_chars=200).replace("|", "/"),
                    "disposition": disp,
                }
            )
        return turn_rows

    @classmethod
    def _extractSection1Regions(cls, markdown_text: str) -> Tuple[str, str]:
        """Return (pre_section2_header_region, section1_body_region)."""
        text = str(markdown_text or "").replace("\r\n", "\n")
        pre_sec2 = re.split(r"^##\s+2\.", text, maxsplit=1, flags=re.MULTILINE)[0]
        matches = list(cls.SECTION1_RE.finditer(text))
        if matches:
            sec1_joined = "\n".join(m.group(1) for m in matches)
            return pre_sec2, sec1_joined
        return pre_sec2, pre_sec2

    @classmethod
    def _extractProseSummary(cls, region_text: str) -> str:
        """Extract 1-sentence prose summary while skipping H1 stamp metadata."""
        scrubbed = cls.INDEX_BLOCK_RE.sub("", str(region_text or ""))
        kept_lines: List[str] = []
        for raw_ln in scrubbed.split("\n"):
            stripped = raw_ln.strip()
            if not stripped or stripped.startswith(("#", "|", "---", "\x60\x60\x60")):
                continue
            if (
                cls.ONE_SENTENCE_RE.match(raw_ln)
                or cls.PIVOTAL_TURNS_RE.match(raw_ln)
                or cls.META_LINE_RE.match(raw_ln)
            ):
                continue
            kept_lines.append(raw_ln)
        extracted = cls.extractFirstSent("\n".join(kept_lines), max_chars=240)
        return "" if extracted == "(no prose text)" else extracted

    @classmethod
    def _derivePivotalFromRows(cls, turn_rows: Sequence[Mapping[str, Any]]) -> str:
        """Derive compact pivotal-turn highlights from parsed turn rows."""
        if not turn_rows:
            return ""
        picks = [
            r
            for r in turn_rows
            if r.get("disposition") in ("APPLIED_ON_DISK", "PROSE_LOCKED_UNPERSISTED")
        ] or list(turn_rows)
        return "; ".join(
            f"T{int(r['turn_index']) :02d}: {cls.cleanPlainLine(str(r['user_intent']), 56)}"
            for r in picks[ : 4]
        )

    @classmethod
    def _readLayerMarkdown(cls, chat_dir: Path, primary_name: str, part_rx: Any) -> str:
        """Read primary Markdown file or concatenated sorted multi-part files."""
        primary = chat_dir / primary_name
        try:
            if not primary.is_symlink() and primary.is_file() and primary.stat().st_size > 0:
                return primary.read_text(encoding="utf-8", errors="replace")
        except OSError:
            pass
        parts: List[str] = []
        for entry in sorted(chat_dir.iterdir(), key=lambda p: p.name):
            if not part_rx.match(entry.name):
                continue
            try:
                if not entry.is_symlink() and entry.is_file() and entry.stat().st_size > 0:
                    parts.append(entry.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                continue
        return "\n\n".join(parts)

    @classmethod
    def parseSummaryMd(
        cls, summary_md: str, section1_only: bool = False
    ) -> Dict[str, Any]:
        """Extract 1-sentence summary, pivotal turns, and Section-1 rows."""
        text = str(summary_md or "").replace("\r\n", "\n")
        pre_sec2, sec1_region = cls._extractSection1Regions(text)
        meta_region = pre_sec2 if section1_only else text
        prose_region = sec1_region if section1_only else text

        m_sum = cls.ONE_SENTENCE_RE.search(meta_region)
        one_sent = (
            cls.cleanPlainLine(m_sum.group(1), max_chars=260)
            if m_sum
            else cls._extractProseSummary(prose_region)
        )
        m_piv = cls.PIVOTAL_TURNS_RE.search(meta_region)
        explicit_piv = (
            cls.cleanPlainLine(m_piv.group(1), max_chars=280) if m_piv else ""
        )
        turn_rows = cls._parseTurnRows(sec1_region)
        piv_turns = explicit_piv or cls._derivePivotalFromRows(turn_rows)
        return {
            "one_sentence_summary": one_sent,
            "pivotal_turns": piv_turns,
            "explicit_pivotal_turns": explicit_piv,
            "turn_rows": turn_rows,
        }

    @classmethod
    def readChatSynthesis(cls, chat_dir: Path) -> Dict[str, Any]:
        """Read 5-file brief from summary.md and turn rows from analysis.md."""
        empty: Dict[str, Any] = {
            "has_synthesis": False, "one_sentence_summary": "",
            "pivotal_turns": "", "turn_rows": [],
        }
        if not chat_dir.is_dir():
            return empty
        sum_md = cls._readLayerMarkdown(chat_dir, "summary.md", cls.PART_SUMMARY_RE)
        ana_md = cls._readLayerMarkdown(chat_dir, "analysis.md", cls.PART_ANALYSIS_RE)
        if not sum_md and not ana_md:
            return empty
        s_p = cls.parseSummaryMd(sum_md) if sum_md else {}
        a_p = cls.parseSummaryMd(ana_md, section1_only=True) if ana_md else {}
        rows = a_p.get("turn_rows") or s_p.get("turn_rows") or []
        one_sent = s_p.get("one_sentence_summary") or a_p.get("one_sentence_summary") or ""
        piv = (
            s_p.get("explicit_pivotal_turns")
            or a_p.get("explicit_pivotal_turns")
            or cls._derivePivotalFromRows(rows)
            or s_p.get("pivotal_turns")
            or ""
        )
        return {
            "has_synthesis": True, "one_sentence_summary": one_sent,
            "pivotal_turns": piv, "turn_rows": rows,
        }

    @classmethod
    def buildFallbackRows(cls, chat: Any, projects_root: Path) -> List[Dict[str, Any]]:
        """Build 1-sentence-per-turn rows directly from unanalyzed Chat turns."""
        rows: List[Dict[str, Any]] = []
        for pos, turn in enumerate(chat.turns, start=1):
            t_idx = turn.turn_index if turn.turn_index is not None else pos
            ts = (
                turn.timestamp_iso[ : 16].replace("T", " ")
                if turn.timestamp_iso
                else (turn.date_ymd or "undated")
            )
            u_ask = cls.extractFirstSent(turn.prompt.markdown, max_chars=140).replace("|", "/")
            r_out = cls.extractFirstSent(turn.response.markdown, max_chars=140).replace("|", "/")
            on_disk = [f for f in turn.response.emitted_files if (projects_root / f).is_file()]
            disp = "APPLIED_ON_DISK" if on_disk else "UNANALYZED_TURN"
            if on_disk and len(r_out) < 110:
                r_out = f"{r_out} (Wrote {', '.join(on_disk[ : 2])})"
            rows.append(
                {
                    "turn_index": t_idx,
                    "timestamp": cls.cleanPlainLine(ts, max_chars=24),
                    "user_intent": u_ask,
                    "assistant_outcome": cls.cleanPlainLine(r_out, max_chars=180).replace("|", "/"),
                    "disposition": disp,
                }
            )
        return rows

    @classmethod
    def resolveMonthSlug(
        cls, first_ymd: Optional[str], last_ymd: Optional[str]
    ) -> str:
        """Resolve YYYY_MM shard suffix from last_ymd or first_ymd."""
        for cand in (last_ymd, first_ymd):
            m = cls.VALID_YM_RE.match(str(cand or "").strip())
            if m and m.group(1) != "0000":
                return f"{m.group(1)}_{m.group(2)}"
        return "UNDATED"

    @classmethod
    def _buildChatItem(
        cls, rec: Mapping[str, Any], paths: Any
    ) -> Optional[Dict[str, Any]]:
        """Build a unified chat index item or return None if worker/dud."""
        chat = rec["chat"]
        arch_info = ArchetypeClassifier.classifyChat(chat)
        if not arch_info["include_in_workspace_chats"]:
            return None
        first_ymd, last_ymd = chat.dateSpanYmd()
        eff_last = (
            last_ymd
            if (last_ymd and last_ymd != "0000-00-00")
            else str(rec.get("date_ymd") or "0000-00-00")
        )
        eff_first = first_ymd if (first_ymd and first_ymd != "0000-00-00") else eff_last
        shard_slug = cls.resolveMonthSlug(eff_first, eff_last)
        parsed = cls.readChatSynthesis(paths.chat_analysis_dir(chat.chat_id))
        has_sum = bool(parsed["has_synthesis"])
        turn_rows = parsed["turn_rows"] or cls.buildFallbackRows(chat, paths.projects_root)
        title_clean = cls.cleanPlainLine(chat.title(), max_chars=92)
        summary_line = parsed["one_sentence_summary"] or (
            f"Unanalyzed {arch_info['archetype']} session starting with: "
            f"{cls.extractFirstSent(chat.turns[0].prompt.markdown, max_chars=160)}"
            if chat.turns
            else title_clean
        )
        piv_line = parsed["pivotal_turns"]
        if not piv_line and turn_rows:
            sample = [turn_rows[0]] + ([turn_rows[-1]] if len(turn_rows) > 1 else [])
            piv_line = "; ".join(
                f"T{r['turn_index'] :02d}: {cls.cleanPlainLine(r['user_intent'], 56)}"
                for r in sample
            )
        verified_files = [
            cls.cleanPlainLine(f, max_chars=80)
            for f in (chat.summaryStats().get("emitted_files") or ())
            if (paths.projects_root / f).is_file()
        ]
        return {
            "chat_id": chat.chat_id, "archetype": arch_info["archetype"],
            "title": title_clean, "turn_count": len(chat.turns),
            "first_ymd": eff_first, "last_ymd": eff_last,
            "sort_epoch": float(rec.get("sort_epoch") or 0.0),
            "has_summary": has_sum, "summary_line": summary_line,
            "pivotal_line": piv_line, "verified_files": verified_files,
            "shard_slug": shard_slug, "shard_rel": f"qs/docs/CHATS_TURNS_{shard_slug}.md",
            "turn_rows": turn_rows,
        }

    @classmethod
    def _formatRootEntry(cls, item: Mapping[str, Any], compact_level: int = 0) -> str:
        """Render one chat block for WORKSPACE_CHATS.md at density level 0 or 1."""
        f_ymd, l_ymd = item["first_ymd"], item["last_ymd"]
        span = f_ymd if f_ymd == l_ymd else f"{f_ymd}..{l_ymd}"
        hdr = (
            f"### @chat:{item['chat_id']} | {span} | {item['turn_count']}T | "
            f"{item['archetype']} | {item['title']}"
        )
        sum_cap = 150 if compact_level >= 1 else 260
        lines = [hdr, "", f"- **Summary:** {cls.cleanPlainLine(item['summary_line'], sum_cap)}"]
        if compact_level == 0 and item.get("pivotal_line"):
            lines.append(f"- **Key Turns:** {item['pivotal_line']}")
        if compact_level == 0 and item.get("verified_files"):
            shown = ", ".join(item["verified_files"][ : 5])
            extra = (
                f" (+{len(item['verified_files']) - 5} more)"
                if len(item["verified_files"]) > 5
                else ""
            )
            lines.append(f"- **Files:** {shown}{extra}")
        lines.append(f"- **Turn Shard:** {item['shard_rel']}")
        return "\n".join(lines)

    @staticmethod
    def _buildOverflowFooter(overflow_items: Sequence[Mapping[str, Any]]) -> str:
        """Format archived earlier-chats footer pointing to monthly shards."""
        if not overflow_items:
            return ""
        oldest_ymd = overflow_items[-1]["first_ymd"]
        newest_ov = overflow_items[0]["last_ymd"]
        ov_shards = ", ".join(sorted({it["shard_rel"] for it in overflow_items}))
        return (
            f"\n\n## Archived Earlier Chats ({len(overflow_items)} Chats, {oldest_ymd}..{newest_ov})\n\n"
            f"- **Full Turn-Level Index Preserved In:** {ov_shards}\n"
        )

    @classmethod
    def renderRootMd(
        cls,
        items: Sequence[Mapping[str, Any]],
        skipped_counts: Mapping[str, int],
        max_bytes: int = MAX_ROOT_BYTES,
    ) -> Tuple[str, Dict[str, Any]]:
        """Render zero-backtick WORKSPACE_CHATS.md bounded to <= max_bytes."""
        analyzed_n = sum(1 for it in items if it["has_summary"])
        shards = sorted({it["shard_rel"] for it in items})
        head_str = "\n".join(
            [
                "# Workspace Gemini Chats Router (Two-Tier Forensic Index)",
                "",
                f"- **Indexed Substantive Chats:** {len(items)} ({analyzed_n} LLM-analyzed, "
                f"{len(items) - analyzed_n} Turn-1 fallback) | "
                f"**Filtered Mechanical/Empty:** worker={skipped_counts.get('worker', 0)}, "
                f"dud={skipped_counts.get('dud', 0)}",
                f"- **Per-Turn Monthly Shards:** {', '.join(shards) if shards else 'none'}",
                "- **Usage:** Reference @chat:<id> and slice per-turn rows from qs/docs/CHATS_TURNS_YYYY_MM.md via Mode B READ.",
                "",
                "## Chronological Chat Directory (Newest First)",
                "",
            ]
        )
        for level in (0, 1):
            body = "\n\n".join(cls._formatRootEntry(it, compact_level=level) for it in items)
            cand = head_str + (body if body else "*(no matching chats)*") + "\n"
            if len(cand.encode("utf-8")) <= max_bytes:
                return cand, {"shown_count": len(items), "overflow_count": 0, "compact_level": level}

        kept: List[Tuple[Mapping[str, Any], str]] = []
        overflow: List[Mapping[str, Any]] = []
        running = len(head_str.encode("utf-8"))
        for it in items:
            blk = cls._formatRootEntry(it, compact_level=1)
            cost = len(blk.encode("utf-8")) + 2
            if running + cost + 900 <= max_bytes:
                kept.append((it, blk))
                running += cost
            else:
                overflow.append(it)
        doc = (head_str + "\n\n".join(b for _, b in kept) + cls._buildOverflowFooter(overflow)).rstrip("\n") + "\n"
        while kept and len(doc.encode("utf-8")) > max_bytes:
            popped, _ = kept.pop()
            overflow.insert(0, popped)
            doc = (head_str + "\n\n".join(b for _, b in kept) + cls._buildOverflowFooter(overflow)).rstrip("\n") + "\n"
        return doc, {"shown_count": len(kept), "overflow_count": len(overflow), "compact_level": 2}

    @classmethod
    def renderShardMd(
        cls, shard_slug: str, shard_items: Sequence[Mapping[str, Any]]
    ) -> str:
        """Render a 1-sentence-per-turn monthly shard with zero inline backticks."""
        ym_display = shard_slug.replace("_", "-")
        tot_turns = sum(len(it["turn_rows"]) for it in shard_items)
        lines = [
            f"# Gemini Chat Per-Turn Ledger - {ym_display}",
            "",
            f"- **Chats in Shard:** {len(shard_items)} | **Total Turns Indexed:** {tot_turns}",
            "",
        ]
        for it in shard_items:
            f_ymd, l_ymd = it["first_ymd"], it["last_ymd"]
            span = f_ymd if f_ymd == l_ymd else f"{f_ymd}..{l_ymd}"
            lines.extend(
                [
                    f"## @chat:{it['chat_id']} - {it['title']}",
                    "",
                    f"- **Span:** {span} | **Turns:** {it['turn_count']} | **Archetype:** {it['archetype']}",
                    f"- **Summary:** {it['summary_line']}",
                    "",
                    "| Turn | Timestamp | User Prompt Intent (1 Sentence) | Assistant Outcome & Disposition (1 Sentence) | Disposition |",
                    "| :--- | :--- | :--- | :--- | :--- |",
                ]
            )
            for row in it["turn_rows"]:
                disp = row.get("disposition") or "UNANALYZED_TURN"
                lines.append(
                    f"| T{row['turn_index'] :02d} | {row['timestamp']} | "
                    f"{row['user_intent']} | {row['assistant_outcome']} | {disp} |"
                )
            lines.append("")
        return "\n".join(lines).rstrip("\n") + "\n"

    @staticmethod
    def _loadDedupRecords(paths: Any, accounts: Sequence[str]) -> List[Dict[str, Any]]:
        """Hydrate and deduplicate cross-account Chat records via public APIs."""
        grouped: Dict[str, List[Dict[str, Any]]] = {}
        for hdr in HeaderCache.loadHeaders(paths, accounts, dedup_cross_account=False):
            grouped.setdefault(str(hdr["chat_id"]), []).append(hdr)
        records: List[Dict[str, Any]] = []
        for cid, grp in grouped.items():
            grp.sort(
                key=lambda r: (
                    not (r["account"] in ("default", "") or str(r["account"]).startswith(("u_", "gaia_"))),
                    r["sort_epoch"],
                    r["turn_count"],
                ),
                reverse=True,
            )
            lead = HeaderCache.hydrateChat(paths, str(grp[0]["account"]), cid)
            if lead is None:
                continue
            comb = model.Chat.fromDict(lead.toDict())
            comb.account = str(grp[0]["account"])
            for other_hdr in grp[1 : ]:
                other_c = HeaderCache.hydrateChat(paths, str(other_hdr["account"]), cid)
                if other_c is not None:
                    comb.mergeChat(other_c)
            records.append(
                {
                    "chat": comb,
                    "date_ymd": grp[0].get("date_ymd"),
                    "sort_epoch": max(float(r.get("sort_epoch") or 0.0) for r in grp),
                }
            )
        return records

    @staticmethod
    def _isPrivacyAllowed(chat: Any, classifier: Any, max_tier: str) -> bool:
        """Return True when chat and all turns satisfy upward taint max_tier."""
        if classifier.normalizeFilter(max_tier) == privacy.SensitivityClassifier.FILTER_ALL:
            return True
        acct = str(getattr(chat, "account", "") or "")
        turns = [
            {
                "prompt_markdown": str(getattr(t.prompt, "markdown", "") or ""),
                "response_markdown": str(getattr(t.response, "markdown", "") or ""),
            }
            for t in (getattr(chat, "turns", None) or ())
        ]
        verdict = classifier.classifyChat(
            {"title": str(chat.title() or ""), "account": acct, "turns": turns},
            stream="gemini",
            scope=acct,
        )
        return bool(classifier.isAllowed(verdict["tier"], max_tier))

    @classmethod
    def compileIndexes(
        cls,
        paths: Any,
        account: Optional[str] = None,
        root_out_path: Optional[Path] = None,
        docs_out_dir: Optional[Path] = None,
        max_root_bytes: int = MAX_ROOT_BYTES,
        max_tier: str = privacy.SensitivityClassifier.TIER_CONFIDENTIAL,
    ) -> Dict[str, Any]:
        """Compile WORKSPACE_CHATS.md and monthly turn shards atomically."""
        accounts = ChatCatalog.discoverAccounts(paths, account=account)
        raw_records = cls._loadDedupRecords(paths, accounts)
        clf = privacy.SensitivityClassifier.fromPaths(paths)
        skipped_counts: Dict[str, int] = {"worker": 0, "dud": 0, "sensitive": 0}
        items: List[Dict[str, Any]] = []
        for rec in raw_records:
            if not cls._isPrivacyAllowed(rec["chat"], clf, max_tier):
                skipped_counts["sensitive"] += 1
                continue
            arch = ArchetypeClassifier.classifyArchetype(rec["chat"])
            if arch in skipped_counts:
                skipped_counts[arch] += 1
                continue
            built = cls._buildChatItem(rec, paths)
            if built is not None:
                items.append(built)
        items.sort(
            key=lambda it: (it["last_ymd"], it["sort_epoch"], it["chat_id"]),
            reverse=True,
        )
        eff_root = (
            Path(root_out_path).expanduser().resolve()
            if root_out_path is not None
            else paths.workspace_chats_md_path()
        )
        eff_docs = (
            Path(docs_out_dir).expanduser().resolve()
            if docs_out_dir is not None
            else paths.docs_dir()
        )
        root_md, root_meta = cls.renderRootMd(items, skipped_counts, max_bytes=max_root_bytes)
        workspace.AtomicFileWriter.write_text_atomic(eff_root, root_md)
        by_shard: Dict[str, List[Dict[str, Any]]] = {}
        for it in items:
            by_shard.setdefault(it["shard_slug"], []).append(it)
        shard_paths: List[Path] = []
        for slug, grp in sorted(by_shard.items()):
            s_path = eff_docs / f"CHATS_TURNS_{slug}.md"
            workspace.AtomicFileWriter.write_text_atomic(s_path, cls.renderShardMd(slug, grp))
            shard_paths.append(s_path)
        return {
            "indexed_chat_count": len(items),
            "skipped_counts": skipped_counts,
            "root_path": eff_root,
            "root_bytes": len(root_md.encode("utf-8")),
            "shard_paths": shard_paths,
            **root_meta,
        }

    # Legacy snake_case 1-line compatibility aliases.
    clean_zero_backtick_line = cleanPlainLine
    clean_plain_line = cleanPlainLine
    extract_first_sentence = extractFirstSent
    extract_first_sent = extractFirstSent
    parse_summary_markdown = parseSummaryMd
    parse_summary_md = parseSummaryMd
    read_chat_synthesis = readChatSynthesis
    build_fallback_turn_rows = buildFallbackRows
    build_fallback_rows = buildFallbackRows
    resolve_month_shard_slug = resolveMonthSlug
    resolve_month_slug = resolveMonthSlug
    render_workspace_chats_markdown = renderRootMd
    render_root_md = renderRootMd
    render_monthly_shard_markdown = renderShardMd
    render_shard_md = renderShardMd
    compile_indexes = compileIndexes
    _build_chat_index_item = _buildChatItem
    _format_root_entry = _formatRootEntry
    _build_overflow_footer = _buildOverflowFooter
