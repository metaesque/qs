import argparse
import json
from pathlib import Path
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .LegacyMigrator import LegacyMigrator
from mxy.core import workspace  # AtomicFileWriter
from mxy.qs import privacy, takeout  # SensitivityClassifier, ProgressReporter
from mxy.qs.takeout.gemini import catalog, digest, store  # ArchetypeClassifier, ChatCatalog, ChatSelector, DigestBundler, IntermediaryStore, TitleAuditor, TranscriptExporter

"""HCIP strategy-chat classifier and normalized 5-file transcript exporter."""

"""HCIP strategy-chat classifier and normalized 5-file transcript exporter."""

import argparse
import json
from pathlib import Path
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .LegacyMigrator import LegacyMigrator
from mxy.core import workspace  # AtomicFileWriter
from mxy.qs import takeout  # ProgressReporter
from mxy.qs.takeout.gemini import catalog, digest, store  # ArchetypeClassifier, ChatCatalog, ChatSelector, DigestBundler, IntermediaryStore, TitleAuditor, TranscriptExporter

_FENCE_RE = re.compile(r"^(?:\x60{3,}|~{3,})")
_DISC_OPEN_RE = re.compile(r"^\[(?:READ|PROBE)(?::[^\]]+)?\]\s*$", re.IGNORECASE)
_DISC_CLOSE_RE = re.compile(r"^\[/(?:READ|PROBE)(?::[^\]]+)?\]\s*$", re.IGNORECASE)
_PACK_START_RE = re.compile(
    r"^(?:#\s*METACLAW\s+(?:MULTI-FILE|DISCOVERY)\s+PACK\b|={24,}\s*$)"
)
_SKIP_PROMPT_LINE_RE = re.compile(
    r"^(?:\[WMC-KV\b|\[WMC-FILE-PAD\b|\[KV-ACK:|-\s*Attached\s+pack:|\U0001f4ca\s*Context\s+Telemetry)"
)
_HCIP_PREFIX_RE = re.compile(
    r"^\s*(?:\[|\()?(hcip|hcip_sim)(?:\]|\))?\s*[:|-]\s*", re.IGNORECASE
)
_CODE_PROJECT_PREFIX_RE = re.compile(
    r"^\s*(?:\[|\()?(qs|gemx|todo|hodo|audiox|metamedia|metafin|hays75|compactorx|common|config)(?:\]|\))?\s*:\s*",
    re.IGNORECASE,
)
_OTHER_CODE_PATH_RE = re.compile(
    r"^(?:qs|gemx|todo|hodo|audiox|metamedia|metafin|hays75|compactorx|common|config)/"
)
_SPRINT_SIGNAL_RE = re.compile(
    r"(?:^#{1,4}\s*AUTO-SPRINT\s+BATCH\b|\[SPRINT\]\s*\{|^#\s*Sprint\s+[A-Za-z0-9_.-]+\s*:)",
    re.IGNORECASE | re.MULTILINE,
)
_STRONG_HCIP_RE = re.compile(
    r"(?:\bhcip\b|\bhcip_sim\b"
    r"|800\s*vdc|venlo\s+greenhouse|50\s*\u00b0?c\s+waste[-\s]+heat"
    r"|behind[-\s]+the[-\s]+meter\s+microgrid|brid\s+turnout"
    r"|vera\s+rubin\s+nvl72|ag[-\s]*compute|agrivoltaic)",
    re.IGNORECASE,
)
_SIZE_SUFFIX_RE = re.compile(
    r"\s*\(\d+(?:\.\d+)?\s*(?:B|KB|MB|GB)\)\s*$", re.IGNORECASE
)


class StrategyChatExporter:
    """Exports tagged HCIP strategy chats into normalized 5-file folders."""

    SCHEMA_VERSION = 1
    DEFAULT_DIRNAME = "hcip_chats"
    MANIFEST_FILENAME = "hcip_strategy_chats.json"
    FIVE_FILES = (
        "transcript.md",
        "analysis.md",
        "summary.md",
        "details.md",
        "conversation.md",
    )
    SIBLING_FILES = ("analysis.md", "summary.md", "details.md", "conversation.md")

    @staticmethod
    def _loadTargetChats(
        paths: Any,
        account: Optional[str],
        chat_ids: Optional[Sequence[str]],
        rep: Any,
    ) -> Tuple[List[Any], Optional[List[str]]]:
        """Load warm headers, resolve selectors, and hydrate Chats."""
        accounts = catalog.ChatCatalog.discoverAccounts(paths, account=account)
        raw_hdrs = catalog.HeaderCache.loadHeaders(
            paths, accounts, dedup_cross_account=False, progress=rep
        )
        tokens = catalog.ChatSelector.parseSelectors(chat_ids)
        wanted = (
            catalog.ChatSelector.resolveIds(
                paths, tokens, account=account, headers=raw_hdrs, strict=True
            )
            if tokens
            else None
        )
        chats = digest.TranscriptExporter._loadCatalogChats(
            paths, accounts, dedup=(account is None), wanted_ids=wanted, raw_headers=raw_hdrs
        )
        return chats, wanted

    @classmethod
    def defaultOutDir(cls, paths: Any) -> Path:
        """Return default qs/data/hcip_chats root for normalized 5-file folders."""
        return paths.dataDir() / cls.DEFAULT_DIRNAME

    @classmethod
    def manifestPath(cls, paths: Any) -> Path:
        """Return canonical qs/data/bundles/hcip_strategy_chats.json path."""
        return paths.bundlesDir() / cls.MANIFEST_FILENAME

    @classmethod
    def _exportMatchingChats(
        cls,
        chats: Sequence[Any],
        paths: Any,
        wanted: Optional[Sequence[str]],
        since_ymd: Optional[str],
        until_ymd: Optional[str],
        include_sprints: bool,
        out_root: Path,
        dry_run: bool,
        rep: Any,
        force: bool = False,
        max_tier: str = privacy.SensitivityClassifier.TIER_CONFIDENTIAL,
    ) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
        """Filter hydrated chats by date/scope/privacy and export folders."""
        norm_since = digest.DigestBundler.normYmdBound(since_ymd)
        norm_until = digest.DigestBundler.normYmdBound(until_ymd)
        ledgers = catalog.TitleAuditor.loadSprintLedgers(paths)
        items: List[Dict[str, Any]] = []
        skipped: Dict[str, int] = {}
        for idx, chat in enumerate(chats, start=1):
            c_start, c_end = chat.dateSpanYmd()
            if (norm_since and c_end and c_end != "0000-00-00" and c_end < norm_since) or (
                norm_until and c_start and c_start != "0000-00-00" and c_start > norm_until
            ):
                skipped["date_filtered"] = skipped.get("date_filtered", 0) + 1
                continue
            verdict = cls.classifyChat(
                chat,
                paths=paths,
                sprint_ledgers=ledgers,
                include_sprints=include_sprints,
                max_tier=max_tier,
            )
            if not verdict["selected"] and (
                not wanted or verdict["reason"] == "excluded_sensitive"
            ):
                rsn = str(verdict["reason"])
                skipped[rsn] = skipped.get(rsn, 0) + 1
                continue
            rec = cls.exportChatFolder(
                chat, paths, verdict, output_dir=out_root, dry_run=dry_run, force=force
            )
            items.append(rec)
            if rep is not None:
                verb = "Unchanged" if rec.get("skipped_unchanged") else "Exported"
                rep.emitStep(
                    "hcip-chats",
                    f"{verb} {chat.chat_id[ : 8]} ({rec['turn_count']}t)",
                    current=idx,
                    total=len(chats),
                )
        return items, skipped

    @classmethod
    def stripBoilerplate(cls, prompt_md: str) -> str:
        """Strip attached packs, discovery blocks, and code fences from prompt."""
        kept: List[str] = []
        in_fence = in_disc = False
        for raw_ln in (prompt_md or "").splitlines():
            s = raw_ln.strip()
            if not in_fence and _PACK_START_RE.match(s):
                break
            if _FENCE_RE.match(s):
                in_fence = not in_fence
                continue
            if in_fence:
                continue
            if _DISC_OPEN_RE.match(s):
                in_disc = True
                continue
            if in_disc:
                if _DISC_CLOSE_RE.match(s):
                    in_disc = False
                continue
            if not s or _SKIP_PROMPT_LINE_RE.match(s):
                continue
            kept.append(s)
        return "\n".join(kept)

    @classmethod
    def buildFolderSlug(cls, chat: Any) -> str:
        """Build deterministic YYYYMMDD-slug-id8 folder name for one Chat."""
        start_ymd, end_ymd = chat.dateSpanYmd()
        eff_ymd = end_ymd if (end_ymd and end_ymd != "0000-00-00") else (start_ymd or "")
        ymd_tok = re.sub(r"[^0-9]", "", eff_ymd)[ : 8] or "00000000"
        raw_title = _HCIP_PREFIX_RE.sub("", str(chat.title() or "").strip())
        words = re.findall(r"[a-z0-9]+", raw_title.lower())
        slug_parts: List[str] = []
        cur_len = 0
        for word in words:
            add_len = len(word) + (1 if slug_parts else 0)
            if cur_len + add_len > 36:
                break
            slug_parts.append(word)
            cur_len += add_len
        slug = "-".join(slug_parts) or "strategy-chat"
        id8 = re.sub(r"[^a-z0-9]", "", str(chat.chat_id or "").lower())[ : 8] or "chat0000"
        return f"{ymd_tok}-{slug}-{id8}"

    @classmethod
    def _readSidecarTags(cls, paths: Optional[Any], chat_id: str) -> List[str]:
        """Collect explicit HCIP scope tags from item_meta.json and analysis."""
        if paths is None:
            return []
        hits: List[str] = []
        a_dir = paths.chatAnalysisDir(chat_id)
        meta_p = a_dir / "item_meta.json"
        if meta_p.is_file():
            try:
                meta = json.loads(meta_p.read_text(encoding="utf-8"))
            except (OSError, ValueError, TypeError):
                meta = None
            if isinstance(meta, Mapping):
                sc = str(meta.get("scope") or "").strip().lower()
                tags = {str(t).strip().lower() for t in (meta.get("tags") or ())}
                if sc in ("hcip", "hcip_sim") or bool(tags & {"hcip", "hcip_sim"}):
                    hits.append("item_meta_tag")
        sig = catalog.TitleAuditor.readSummarySignals(paths, chat_id)
        scopes = {str(s).strip().lower() for s in (sig.get("scopes") or ())}
        if scopes & {"hcip", "hcip_sim"}:
            hits.append("analysis_scope_tag")
        return hits

    @classmethod
    def _collectSignals(
        cls, chat: Any, paths: Optional[Any] = None
    ) -> Tuple[List[str], List[str], bool]:
        """Return (explicit_reasons, domain_reasons, is_other_code_project)."""
        explicit: List[str] = []
        domain: List[str] = []
        title_str = str(chat.title() or "").strip()
        raw_tags = {str(t).strip().lower() for t in (getattr(chat, "tags", None) or ())}
        if raw_tags & {"hcip", "hcip_sim"}:
            explicit.append("chat_tag")
        if _HCIP_PREFIX_RE.match(title_str):
            explicit.append("title_scope_tag")
        explicit.extend(cls._readSidecarTags(paths, chat.chat_id))
        saw_hcip_file = saw_other_file = saw_hcip_att = saw_prompt_dom = False
        for turn in chat.turns:
            for ef in getattr(turn.response, "emitted_files", None) or ():
                s_ef = str(ef or "").strip().lstrip("./")
                if s_ef.startswith(("hcip/", "hcip_sim/")):
                    saw_hcip_file = True
                elif _OTHER_CODE_PATH_RE.match(s_ef):
                    saw_other_file = True
            for att_name in turn.prompt.attachmentNames():
                clean_att = _SIZE_SUFFIX_RE.sub("", str(att_name or "").strip()).lower()
                leaf = clean_att.rsplit("/", 1)[-1]
                if leaf.startswith("hcip") or "/hcip/" in clean_att or "/hcip_sim/" in clean_att:
                    saw_hcip_att = True
            if not saw_prompt_dom and _STRONG_HCIP_RE.search(
                cls.stripBoilerplate(turn.prompt.markdown or "")
            ):
                saw_prompt_dom = True
        if saw_hcip_file:
            explicit.append("hcip_emitted_file")
        if saw_hcip_att:
            explicit.append("hcip_attachment")
        if _STRONG_HCIP_RE.search(title_str):
            domain.append("title_domain")
        if saw_prompt_dom:
            domain.append("prompt_domain")
        other_code = bool(_CODE_PROJECT_PREFIX_RE.match(title_str)) or (
            saw_other_file and not saw_hcip_file
        )
        return explicit, domain, other_code

    @staticmethod
    def _isPrivacyAllowed(
        chat: Any, paths: Optional[Any], max_tier: str
    ) -> bool:
        """Return True when chat and all turns pass SensitivityClassifier gate."""
        clf_cls = privacy.SensitivityClassifier
        if clf_cls.normalizeFilter(max_tier) == clf_cls.FILTER_ALL:
            return True
        clf = clf_cls.fromPaths(paths) if paths is not None else clf_cls()
        acct = str(getattr(chat, "account", "") or "")
        turns = [
            {
                "prompt_markdown": str(getattr(t.prompt, "markdown", "") or ""),
                "response_markdown": str(getattr(t.response, "markdown", "") or ""),
            }
            for t in (getattr(chat, "turns", None) or ())
        ]
        pv = clf.classifyChat(
            {"title": str(chat.title() or ""), "account": acct, "turns": turns},
            stream="gemini",
            scope=acct,
        )
        return bool(clf.isAllowed(pv["tier"], max_tier))

    @classmethod
    def classifyChat(
        cls,
        chat: Any,
        paths: Optional[Any] = None,
        sprint_ledgers: Optional[Mapping[str, Any]] = None,
        include_sprints: bool = False,
        max_tier: str = privacy.SensitivityClassifier.TIER_CONFIDENTIAL,
    ) -> Dict[str, Any]:
        """Classify whether chat is an eligible HCIP strategy/architecture chat."""
        if not getattr(chat, "turns", None):
            return {"selected": False, "reason": "empty_chat", "archetype": "dud", "match_reasons": []}
        if not cls._isPrivacyAllowed(chat, paths, max_tier):
            return {"selected": False, "reason": "excluded_sensitive", "archetype": "other", "match_reasons": []}
        arch_info = catalog.ArchetypeClassifier.classifyChat(chat)
        arch = str(arch_info["archetype"])
        if arch in (
            catalog.ArchetypeClassifier.ARCHETYPE_WORKER,
            catalog.ArchetypeClassifier.ARCHETYPE_DUD,
        ):
            return {"selected": False, "reason": f"excluded_{arch}", "archetype": arch, "match_reasons": []}
        by_chat = (sprint_ledgers or {}).get("by_chat_id") or {}
        has_sp_turn = any(
            bool(_SPRINT_SIGNAL_RE.search(t.prompt.markdown or "") or _SPRINT_SIGNAL_RE.search(t.response.markdown or ""))
            for t in chat.turns[ : 3]
        )
        is_sprint = (
            arch == catalog.ArchetypeClassifier.ARCHETYPE_SPRINT
            or bool(getattr(chat, "sprint_id", None))
            or str(chat.chat_id).lower() in by_chat
            or has_sp_turn
        )
        if is_sprint and not include_sprints:
            return {"selected": False, "reason": "excluded_sprint", "archetype": "sprint", "match_reasons": []}
        explicit, domain, other_code = cls._collectSignals(chat, paths=paths)
        if other_code and not explicit:
            return {"selected": False, "reason": "non_hcip_project_scope", "archetype": arch, "match_reasons": []}
        reasons = list(dict.fromkeys([*explicit, *domain]))
        if not reasons:
            return {"selected": False, "reason": "non_hcip", "archetype": arch, "match_reasons": []}
        return {
            "selected": True,
            "reason": reasons[0],
            "archetype": "sprint" if is_sprint else arch,
            "match_reasons": reasons,
        }

    @staticmethod
    def _findPriorFolder(output_root: Path, chat_id: str, target_dir: Path) -> Optional[Path]:
        """Locate an earlier exported folder for chat_id across title renames."""
        if not output_root.is_dir():
            return None
        cid_low = chat_id.lower()
        id8 = re.sub(r"[^a-z0-9]", "", cid_low)[ : 8]
        for cand in sorted(output_root.glob(f"*-{id8}")):
            if not cand.is_dir() or cand.resolve() == target_dir.resolve():
                continue
            meta_p = cand / "item_meta.json"
            if not meta_p.is_file():
                continue
            try:
                raw = json.loads(meta_p.read_text(encoding="utf-8"))
            except (OSError, ValueError, TypeError):
                raw = None
            if isinstance(raw, Mapping) and str(raw.get("chat_id") or "").lower() == cid_low:
                return cand
        return None

    @classmethod
    def _syncSiblings(
        cls, ana_dir: Path, dest_dir: Path, prior_dir: Optional[Path], dry_run: bool
    ) -> Dict[str, bool]:
        """Promote legacy Layer-A summaries and preserve 5-file siblings."""
        if ana_dir.is_dir():
            LegacyMigrator.promoteSummary(ana_dir, dry_run=dry_run)
        if dest_dir != ana_dir and dest_dir.is_dir():
            LegacyMigrator.promoteSummary(dest_dir, dry_run=dry_run)
        if prior_dir is not None and prior_dir.is_dir():
            LegacyMigrator.promoteSummary(prior_dir, dry_run=dry_run)
        present: Dict[str, bool] = {"transcript.md": True}
        for sib in cls.SIBLING_FILES:
            sources = [
                p / sib
                for p in (dest_dir, ana_dir, prior_dir)
                if p is not None and (p / sib).is_file() and (p / sib).stat().st_size > 0
            ]
            if not sources:
                present[sib] = False
                continue
            present[sib] = True
            if dry_run:
                continue
            body = sources[0].read_text(encoding="utf-8")
            for dst_root in (ana_dir, dest_dir):
                dst_p = dst_root / sib
                if not dst_p.is_file() or dst_p.stat().st_size == 0:
                    dst_root.mkdir(parents=True, exist_ok=True)
                    workspace.AtomicFileWriter.write_text_atomic(dst_p, body)
        return present

    @staticmethod
    def _sourceMtimeNs(paths: Any, chat: Any) -> int:
        """Return max mtime_ns across mirror and Tier-2 JSON files for chat."""
        acct = str(getattr(chat, "account", "") or "default")
        cid = str(chat.chat_id).strip().lower()
        cands = (
            paths.chat_mirrors_dir(acct) / cid / "chat.json",
            store.IntermediaryStore(paths, acct).chatPath(cid),
        )
        best = 0
        for p in cands:
            try:
                if p.is_file():
                    best = max(best, int(p.stat().st_mtime_ns))
            except OSError:
                continue
        return best

    @staticmethod
    def _isUnchanged(
        dest_dir: Path, ana_dir: Path, chat: Any, src_mtime_ns: int, force: bool
    ) -> Tuple[bool, Optional[Dict[str, Any]]]:
        """Check whether exported transcript.md matches source mtime and turns."""
        if force:
            return False, None
        dest_tr, ana_tr, meta_p = (
            dest_dir / "transcript.md",
            ana_dir / "transcript.md",
            dest_dir / "item_meta.json",
        )
        if not (dest_tr.is_file() and ana_tr.is_file() and meta_p.is_file()):
            return False, None
        try:
            raw = json.loads(meta_p.read_text(encoding="utf-8"))
            tr_mtime = int(dest_tr.stat().st_mtime_ns)
        except (OSError, ValueError, TypeError):
            return False, None
        if not isinstance(raw, Mapping):
            return False, None
        clean_title = str(chat.title() or "").replace("\x60", "")
        if (
            int(raw.get("turn_count") or -1) == len(chat.turns)
            and str(raw.get("title") or "") == clean_title
            and int(raw.get("source_mtime_ns", -1)) == src_mtime_ns
            and (src_mtime_ns == 0 or tr_mtime >= src_mtime_ns)
        ):
            return True, dict(raw)
        return False, None

    @classmethod
    def _buildMetaDoc(
        cls,
        chat: Any,
        paths: Any,
        match_info: Mapping[str, Any],
        tr_meta: Mapping[str, Any],
        ana_dir: Path,
        dest_dir: Path,
        five_rels: Dict[str, str],
        missing: List[str],
        src_mtime_ns: int,
    ) -> Dict[str, Any]:
        """Build item_meta.json payload for one exported HCIP chat folder."""
        c_start, c_end = chat.dateSpanYmd()
        eff_ymd = c_end if (c_end and c_end != "0000-00-00") else (c_start or "0000-00-00")
        return {
            "schema_version": cls.SCHEMA_VERSION,
            "stream": "gemini_strategy_chat",
            "scope": "hcip",
            "chat_id": str(chat.chat_id),
            "account": str(chat.account or "default"),
            "title": str(chat.title() or "").replace("\x60", ""),
            "archetype": str(match_info.get("archetype") or tr_meta["archetype"]),
            "date_ymd": eff_ymd,
            "turn_count": len(chat.turns),
            "source_mtime_ns": src_mtime_ns,
            "skipped_unchanged": False,
            "transcript_bytes": tr_meta["output_bytes"],
            "match_reasons": list(match_info.get("match_reasons") or ()),
            "analysis_dir_rel": paths.lexicalRel(ana_dir),
            "folder_rel": paths.lexicalRel(dest_dir),
            "transcript_rel": paths.lexicalRel(dest_dir / "transcript.md"),
            "five_files": five_rels,
            "missing_files": missing,
            "five_file_complete": len(missing) == 0,
        }

    @classmethod
    def exportChatFolder(
        cls,
        chat: Any,
        paths: Any,
        match_info: Mapping[str, Any],
        output_dir: Optional[Path] = None,
        dry_run: bool = False,
        force: bool = False,
    ) -> Dict[str, Any]:
        """Export one HCIP chat into its normalized 5-file transcript.md folder."""
        ana_dir = paths.chatAnalysisDir(chat.chat_id).resolve()
        out_root = (
            Path(output_dir).expanduser().resolve()
            if output_dir is not None
            else cls.defaultOutDir(paths).resolve()
        )
        in_place = out_root == (paths.dataDir() / "analysis").resolve()
        folder_slug = chat.chat_id if in_place else cls.buildFolderSlug(chat)
        dest_dir = ana_dir if in_place else (out_root / folder_slug)
        prior_dir = None if in_place else cls._findPriorFolder(out_root, chat.chat_id, dest_dir)
        present = cls._syncSiblings(ana_dir, dest_dir, prior_dir, dry_run=dry_run)
        src_mtime_ns = cls._sourceMtimeNs(paths, chat)
        unchanged, prev_meta = cls._isUnchanged(dest_dir, ana_dir, chat, src_mtime_ns, force)
        five_rels = {
            fn: paths.lexicalRel(dest_dir / fn) for fn in cls.FIVE_FILES if present.get(fn)
        }
        missing = [fn for fn in cls.FIVE_FILES if not present.get(fn)]
        if unchanged and prev_meta is not None:
            meta_doc = {
                **prev_meta,
                "five_files": five_rels,
                "missing_files": missing,
                "five_file_complete": len(missing) == 0,
                "source_mtime_ns": src_mtime_ns,
                "skipped_unchanged": True,
            }
            if not dry_run and missing != list(prev_meta.get("missing_files") or ()):
                workspace.AtomicFileWriter.write_json_atomic(dest_dir / "item_meta.json", meta_doc)
            return meta_doc
        doc, tr_meta = digest.TranscriptExporter.renderTranscript(chat, paths.projects_root)
        meta_doc = cls._buildMetaDoc(
            chat, paths, match_info, tr_meta, ana_dir, dest_dir, five_rels, missing, src_mtime_ns
        )
        if not dry_run:
            ana_dir.mkdir(parents=True, exist_ok=True)
            dest_dir.mkdir(parents=True, exist_ok=True)
            workspace.AtomicFileWriter.write_text_atomic(ana_dir / "transcript.md", doc)
            if dest_dir != ana_dir:
                workspace.AtomicFileWriter.write_text_atomic(dest_dir / "transcript.md", doc)
            workspace.AtomicFileWriter.write_json_atomic(dest_dir / "item_meta.json", meta_doc)
        return meta_doc

    @classmethod
    def exportChats(
        cls,
        paths: Any,
        account: Optional[str] = None,
        chat_ids: Optional[Sequence[str]] = None,
        since_ymd: Optional[str] = None,
        until_ymd: Optional[str] = None,
        include_sprints: bool = False,
        output_dir: Optional[str | Path] = None,
        manifest_path: Optional[str | Path] = None,
        dry_run: bool = False,
        progress: Any = None,
        force: bool = False,
        max_tier: str = privacy.SensitivityClassifier.TIER_CONFIDENTIAL,
    ) -> Dict[str, Any]:
        """Filter HCIP strategy chats and incrementally export 5-file folders."""
        rep = takeout.ProgressReporter.coerce(progress, use_scoped_default=False)
        chats, wanted = cls._loadTargetChats(paths, account, chat_ids, rep)
        out_root = (
            Path(output_dir).expanduser().resolve()
            if output_dir is not None
            else cls.defaultOutDir(paths).resolve()
        )
        man_file = (
            Path(manifest_path).expanduser().resolve()
            if manifest_path is not None
            else cls.manifestPath(paths).resolve()
        )
        items, skipped = cls._exportMatchingChats(
            chats, paths, wanted, since_ymd, until_ymd,
            include_sprints, out_root, dry_run, rep, force=force, max_tier=max_tier,
        )
        items.sort(key=lambda r: (str(r["date_ymd"]), str(r["chat_id"])), reverse=True)
        out_rels = [it["transcript_rel"] for it in items]
        man_rel = paths.lexicalRel(man_file)
        unchanged_n = sum(1 for it in items if it.get("skipped_unchanged"))
        payload = {
            "schema_version": cls.SCHEMA_VERSION,
            "exported_count": len(items),
            "written_count": len(items) - unchanged_n,
            "unchanged_count": unchanged_n,
            "complete_five_file_count": sum(1 for it in items if it["five_file_complete"]),
            "output_root_rel": paths.lexicalRel(out_root),
            "manifest_rel_path": man_rel,
            "dry_run": bool(dry_run),
            "skipped_counts": skipped,
            "output_rel_paths": [*out_rels, *([] if dry_run else [man_rel])],
            "items": items,
        }
        if not dry_run:
            man_file.parent.mkdir(parents=True, exist_ok=True)
            workspace.AtomicFileWriter.write_json_atomic(man_file, payload)
        return payload

    @classmethod
    def configureParser(cls, sub: Any) -> argparse.ArgumentParser:
        """Register zero-CWD export-hcip-chats subcommand on qs_takeout.py."""
        p_hc = sub.add_parser(
            "export-hcip-chats",
            help="Export tagged HCIP strategy chats into normalized 5-file transcript folders.",
        )
        p_hc.add_argument("-a", "--account", default=None, metavar="ACCOUNT")
        p_hc.add_argument(
            "-c", "--chat", action="append", dest="chat_ids", default=None, metavar="CHAT_ID"
        )
        p_hc.add_argument("--since", "--start", dest="since_ymd", default=None, metavar="YYYY-MM-DD")
        p_hc.add_argument("--until", "--end", dest="until_ymd", default=None, metavar="YYYY-MM-DD")
        p_hc.add_argument(
            "--include-sprints",
            action="store_true",
            help="Include HCIP-scoped automated sprint chats alongside strategy chats.",
        )
        p_hc.add_argument(
            "--max-tier",
            choices=privacy.SensitivityClassifier.VALID_FILTERS,
            default=privacy.SensitivityClassifier.TIER_CONFIDENTIAL,
            help="Maximum privacy tier included (default: confidential).",
        )
        p_hc.add_argument("--force", action="store_true", help="Rewrite unchanged transcript.md files.")
        p_hc.add_argument("-o", "--output-dir", default=None, metavar="DIR")
        p_hc.add_argument("--manifest-out", default=None, metavar="PATH")
        p_hc.add_argument("--dry-run", action="store_true")
        p_hc.add_argument("-q", "--quiet", action="store_true")
        p_hc.add_argument("--json", action="store_true", dest="as_json")
        return p_hc

    @classmethod
    def runCli(cls, paths: Any, args: argparse.Namespace) -> int:
        """Execute export-hcip-chats CLI subcommand and emit Output receipts."""
        show_prog = not bool(getattr(args, "as_json", False)) and not bool(
            getattr(args, "quiet", False)
        )
        rep = takeout.ProgressReporter.forStdout(stage="hcip-chats", enabled=show_prog)
        res = cls.exportChats(
            paths=paths,
            account=getattr(args, "account", None),
            chat_ids=getattr(args, "chat_ids", None),
            since_ymd=getattr(args, "since_ymd", None),
            until_ymd=getattr(args, "until_ymd", None),
            include_sprints=bool(getattr(args, "include_sprints", False)),
            output_dir=getattr(args, "output_dir", None),
            manifest_path=getattr(args, "manifest_out", None),
            dry_run=bool(getattr(args, "dry_run", False)),
            progress=rep,
            force=bool(getattr(args, "force", False)),
            max_tier=str(
                getattr(
                    args, "max_tier", privacy.SensitivityClassifier.TIER_CONFIDENTIAL
                )
                or privacy.SensitivityClassifier.TIER_CONFIDENTIAL
            ),
        )
        if getattr(args, "as_json", False):
            print(json.dumps(res, indent=2, ensure_ascii=False))
            return 0
        tag = "[DRY-RUN]" if res["dry_run"] else "[EXPORT-HCIP-CHATS]"
        skip_tot = sum(int(v) for v in (res["skipped_counts"] or {}).values())
        print(
            f"{tag} Exported={res['exported_count']} strategy chat(s) "
            f"(Written={res['written_count']}, Unchanged={res['unchanged_count']}) | "
            f"Complete5File={res['complete_five_file_count']}/{res['exported_count']} | "
            f"Skipped={skip_tot} -> {res['output_root_rel']}"
        )
        for rel in res["output_rel_paths"]:
            print(f"  Output: {rel}")
        return 0


def _bindExporterAliases() -> None:
    """Bind legacy snake_case method descriptors onto StrategyChatExporter."""
    for alias, target in (
        ("default_out_dir", "defaultOutDir"),
        ("manifest_path", "manifestPath"),
        ("strip_boilerplate", "stripBoilerplate"),
        ("build_folder_slug", "buildFolderSlug"),
        ("classify_chat", "classifyChat"),
        ("export_chat_folder", "exportChatFolder"),
        ("export_chats", "exportChats"),
        ("configure_parser", "configureParser"),
        ("run_cli", "runCli"),
    ):
        setattr(StrategyChatExporter, alias, StrategyChatExporter.__dict__[target])


_bindExporterAliases()
