"""Compact '<scope>: <outcome>' chat title auditor and metadata updater."""

import argparse
import datetime
import json
from pathlib import Path
import re
import sys
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from .ChatCatalog import ChatCatalog
from .HeaderCache import HeaderCache
from .IndexCompiler import IndexCompiler
from mxy import qs  # Paths
from mxy.core import workspace  # AtomicFileWriter
from mxy.qs.takeout.gemini import model, store  # Chat, IntermediaryStore
from .TitleNormalizer import TitleNormalizer


class TitleAuditor:
    """Audits and repairs chat titles into <=48-char '<scope>: <outcome>'."""

    DEFAULT_MAX_CHARS: int = 48
    WORKSPACE_SCOPES: Tuple[str, ...] = TitleNormalizer.REPO_SCOPES
    DOMAIN_SCOPES: Tuple[str, ...] = TitleNormalizer.LIFE_SCOPES
    SPRINT_PREFIX_MAP: Tuple[Tuple[str, str], ...] = TitleNormalizer.SPRINT_PREFIX_MAP
    DOMAIN_KEYWORDS: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
        ("Tax", ("ita ", "s. 256", "section 256", "small business deduction", "cra ", "gst/hst", "t2 ", "tax ")),
        ("Legal", ("stringam", "incorporat", "shareholder", "bylaw", "unanimous", "liability")),
        ("Ceramics", ("ceramic", "kiln", "kaolin", "epk", "glaze", "pottery", "clay body")),
        ("Travel", ("kodiak", "campground", "buenos aires", "montevideo", "vietnam", "itinerary", "flight")),
        ("DnD", ("d&d", "dungeons", "5.5e", "5e ", "warlock", "paladin", "ttrpg", "fizban")),
        ("Crypto", ("cold-storage", "bitcoin", "ethereum", "solana", "crypto", "hardware wallet")),
        ("Health", ("workout", "sleep", "emergency physician", "calorie", "hiking", "clinical")),
        ("Phil", ("eudaimonia", "hedonia", "ontology", "metaphysics", "post-labor", "gratitude")),
        ("Hardware", ("dgx spark", "mac studio", "victron", "lifepo4", "starlink", "gmktec")),
        ("Family", ("holst farms", "anniversary", "todd", "sherry", "paige")),
    )

    TITLE_PREFIX_RE = re.compile(r"^([A-Za-z0-9_./-]+)\s*:\s*(.+)$")
    CODE_PREFIX_RE = re.compile(r"^code/([A-Za-z0-9_.-]+)$", re.IGNORECASE)
    SPRINT_MENTION_RE = re.compile(
        r"(?:#\s*)?\bSprint\s+([A-Za-z0-9][A-Za-z0-9_.-]{1,44})(?:\s*[:\u2014-]\s*(.+))?",
        re.IGNORECASE,
    )
    WORKSPACE_PATH_RE = re.compile(
        r"\b(chelax|gemx|todo|qs|common|audiox|metamedia|rfq|metafin|hcip_sim|hcip|hays75|compactorx|config|meta)"
        r"/(lib|bin|tests|docs|ext|web|prompts|Makefile|\.gitignore)\b"
    )
    APP_CHAT_ID_RE = re.compile(r"(?:^|/app/)([0-9a-f]{12,32})(?:[/?#]|$)", re.IGNORECASE)
    GENERIC_TITLE_RE = re.compile(
        r"^(?:\(?untitled(?:\s+chat)?\)?|new\s+chat|attachments\s*:.*|metaclaw\s+multi-file\s+pack.*)$",
        re.IGNORECASE,
    )
    PACK_NOISE_LINE_RE = re.compile(
        r"^(?:#\s*METACLAW\b|Generated\s*:|Files\s*:|Manifest\s*:|={8,}|FILE:\s+|\-\s+\S+\s+\|\s+\d+\s+lines)",
        re.IGNORECASE,
    )
    FILLER_WORDS = frozenset({"the", "and", "for", "with", "into", "across", "from", "via"})
    CANON_SPRINT_TITLE_RE = re.compile(
        r"^([a-z][a-z0-9_-]{1,20}): Sprint ([A-Za-z0-9][A-Za-z0-9_.-]{1,44})$"
    )

    def __init__(
        self,
        paths: Optional[Any] = None,
        max_chars: int = DEFAULT_MAX_CHARS,
        clock_fn: Optional[Callable[[], str]] = None,
    ) -> None:
        """Bind Paths, target title length cap, and deterministic UTC clock."""
        if int(max_chars) < 20:
            raise ValueError(f"max_chars must be >= 20; got {max_chars!r}.")
        self.paths: Any = paths if paths is not None else qs.Paths()
        self.max_chars: int = int(max_chars)
        self.clock_fn: Callable[[], str] = clock_fn if clock_fn is not None else self._utcNowIso

    @staticmethod
    def _utcNowIso() -> str:
        """Return current UTC timestamp formatted as YYYY-MM-DDTHH:MM:SSZ."""
        return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    @classmethod
    def loadSprintLedgers(cls, paths: Any) -> Dict[str, Dict[str, Any]]:
        """Read todo/data/sprints/*.json read-only into sprint and chat maps."""
        sprints_dir = paths.projects_root / "todo" / "data" / "sprints"
        by_sprint: Dict[str, Dict[str, Any]] = {}
        by_chat: Dict[str, Dict[str, Any]] = {}
        if not sprints_dir.is_dir():
            return {"by_sprint_id": by_sprint, "by_chat_id": by_chat}
        for path in sorted(sprints_dir.glob("*.json")):
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if not isinstance(raw, Mapping):
                continue
            sid = str(raw.get("sprint_id") or path.stem).strip()
            targets = [
                str(p).strip().lower()
                for p in (raw.get("target_projects") or ())
                if TitleNormalizer.normScope(str(p)) in cls.WORKSPACE_SCOPES
            ]
            entry = {
                "sprint_id": sid,
                "title": str(raw.get("title") or "").strip(),
                "target_projects": targets,
            }
            by_sprint[sid.lower()] = by_sprint[path.stem.lower()] = entry
            for key in ("chat_id", "active_chat_id", "chat_scope", "scope"):
                m_cid = cls.APP_CHAT_ID_RE.search(str(raw.get(key) or "").strip())
                if m_cid:
                    by_chat[m_cid.group(1).lower()] = entry
        return {"by_sprint_id": by_sprint, "by_chat_id": by_chat}

    @classmethod
    def _readLayerARecordsText(cls, chat_dir: Path) -> str:
        """Read analysis.md or parts first, falling back to legacy summary.md."""
        if not chat_dir.is_dir():
            return ""
        ana_p = chat_dir / "analysis.md"
        if not ana_p.is_symlink() and ana_p.is_file() and ana_p.stat().st_size > 0:
            return ana_p.read_text(encoding="utf-8", errors="replace")
        entries = [
            p for p in sorted(chat_dir.iterdir(), key=lambda x: x.name)
            if not p.is_symlink() and p.is_file() and p.stat().st_size > 0
        ]
        ana_parts = [
            p.read_text(encoding="utf-8", errors="replace")
            for p in entries if IndexCompiler.PART_ANALYSIS_RE.match(p.name)
        ]
        if ana_parts:
            return "\n".join(ana_parts)
        sum_parts = [
            p.read_text(encoding="utf-8", errors="replace")
            for p in entries if IndexCompiler.PART_SUMMARY_RE.match(p.name)
        ]
        sum_p = chat_dir / "summary.md"
        if not sum_p.is_symlink() and sum_p.is_file() and sum_p.stat().st_size > 0:
            sum_txt = sum_p.read_text(encoding="utf-8", errors="replace")
            if not (sum_parts and "[RECORDS_JSONL]" not in sum_txt.upper()):
                return sum_txt
        return "\n".join(sum_parts)

    @classmethod
    def readSummarySignals(cls, paths: Any, chat_id: str) -> Dict[str, Any]:
        """Read 1-sentence brief from summary.md and scopes from analysis.md."""
        chat_dir = paths.chat_analysis_dir(chat_id)
        if not chat_dir.is_dir():
            return {"one_sentence": "", "record_scopes": []}
        synth = IndexCompiler.readChatSynthesis(chat_dir)
        one_sent = IndexCompiler.cleanPlainLine(
            str(synth.get("one_sentence_summary") or ""), max_chars=240
        )
        scopes: List[str] = []
        for raw_ln in cls._readLayerARecordsText(chat_dir).splitlines():
            ln = raw_ln.strip()
            if not (ln.startswith("{") and ln.endswith("}")):
                continue
            try:
                obj = json.loads(ln)
            except ValueError:
                continue
            if not isinstance(obj, Mapping):
                continue
            kind = str(obj.get("kind") or ("STORY" if obj.get("story_slug") else "")).strip().upper()
            if kind and kind not in ("MEM", "STORY"):
                continue
            sc = str(obj.get("scope") or obj.get("story_slug") or obj.get("slug") or "").strip().lower()
            if sc and sc not in scopes:
                scopes.append(sc)
        return {"one_sentence": one_sent, "record_scopes": scopes}

    @classmethod
    def _countProjectHits(cls, chat: Any) -> Dict[str, int]:
        """Count weighted workspace project path references across turns."""
        hits: Dict[str, int] = {}
        for turn in chat.turns:
            for rel_f in turn.response.emitted_files:
                raw_top = str(rel_f).lstrip("/").split("/", 1)[0].lower()
                top = TitleNormalizer.normScope(raw_top) or raw_top
                if top in cls.WORKSPACE_SCOPES and top != "wmc":
                    hits[top] = hits.get(top, 0) + 5
            for blob in (turn.prompt.markdown, turn.response.markdown):
                if not blob:
                    continue
                for m_path in cls.WORKSPACE_PATH_RE.finditer(blob):
                    raw_proj, sub = m_path.group(1).lower(), m_path.group(2).lower()
                    if raw_proj == "config" and sub == "prompts" and "profiles/" in blob:
                        continue
                    proj = TitleNormalizer.normScope(raw_proj) or raw_proj
                    if proj in cls.WORKSPACE_SCOPES:
                        hits[proj] = hits.get(proj, 0) + 2
        return hits

    @classmethod
    def _resolveSprintScope(
        cls,
        sprint_id: str,
        ledger_entry: Optional[Mapping[str, Any]],
        path_hits: Mapping[str, int],
    ) -> Optional[str]:
        """Resolve authoritative canonical repo scope from sprint metadata."""
        raw_targets = list(ledger_entry.get("target_projects") or ()) if ledger_entry else []
        targets: List[str] = []
        for item in raw_targets:
            norm_t = TitleNormalizer.normScope(str(item))
            if norm_t in cls.WORKSPACE_SCOPES and norm_t not in targets:
                targets.append(norm_t)
        if len(targets) == 1:
            return targets[0]
        mapped_pfx = TitleNormalizer.mapSprintPrefix(sprint_id)
        if mapped_pfx and (not targets or mapped_pfx in targets):
            return mapped_pfx
        if targets:
            ranked = sorted(
                targets,
                key=lambda p: (path_hits.get(p, 0), -targets.index(p)),
                reverse=True,
            )
            if path_hits.get(ranked[0], 0) > 0 or len(targets) == 2:
                return ranked[0]
            l_title = str((ledger_entry or {}).get("title") or "").lower()
            for cand in targets:
                if cand in l_title:
                    return cand
            return "wmc" if len(targets) >= 3 else targets[0]
        return mapped_pfx

    @classmethod
    def _extractTurn1Topic(cls, chat: Any) -> Tuple[Optional[str], Optional[str], str]:
        """Extract verified (sprint_id, sprint_headline, first_topic) from Turn 1."""
        cur_title = chat.title()
        sid: Optional[str] = chat.sprint_id
        s_head: Optional[str] = None
        probes = (cur_title, chat.turns[0].prompt.markdown if chat.turns else "")
        for probe in probes:
            cand_id, cand_head = TitleNormalizer.extractSprint(probe)
            if cand_id:
                sid = sid or cand_id
                if cand_head and not s_head:
                    s_head = cand_head
        topic = ""
        if chat.turns:
            cleaned = model.Chat.LEADING_TAG_STRIP_RE.sub("", chat.turns[0].prompt.markdown or "")
            for raw_ln in cleaned.splitlines():
                ln = raw_ln.strip().lstrip("#*- ").strip()
                if not ln or cls.PACK_NOISE_LINE_RE.match(ln) or ln.startswith("[WMC-"):
                    continue
                topic = ln
                break
        return sid, s_head, topic

    @classmethod
    def _inferFallbackScope(
        cls,
        raw_pfx: str,
        cur_title: str,
        summary_sig: Mapping[str, Any],
        t1_topic: str,
    ) -> Tuple[str, str]:
        """Resolve canonical repo or life scope from prefix, records, or text."""
        if TitleNormalizer.isCanonicalScope(raw_pfx):
            return raw_pfx, "existing_prefix"
        norm_pfx = TitleNormalizer.normScope(raw_pfx)
        if norm_pfx is not None:
            return norm_pfx, "normalized_prefix"
        for rec_sc in summary_sig.get("record_scopes") or ():
            mapped_rec = TitleNormalizer.normScope(str(rec_sc))
            if mapped_rec is not None:
                return mapped_rec, "record_scopes"
        blob = " ".join(
            [cur_title, str(summary_sig.get("one_sentence") or ""), t1_topic]
        ).lower()
        if any(k in blob for k in ("hcip", "800 vdc", "venlo", "ag-energy", "agrivoltaic")):
            return "hcip", "domain_keywords"
        for dom, kw_list in cls.DOMAIN_KEYWORDS:
            if any(kw in blob for kw in kw_list):
                return dom, "domain_keywords"
        scope = "AI" if any(w in blob for w in ("gemini", "llm", "token", "model")) else "Chat"
        return scope, "default_domain"

    @classmethod
    def inferScopeSprint(
        cls, chat: Any, ledgers: Mapping[str, Any], summary_sig: Mapping[str, Any]
    ) -> Dict[str, Any]:
        """Infer canonical scope, sprint metadata, and raw outcome phrase."""
        cur_title = chat.title().strip()
        by_sprint, by_chat = ledgers.get("by_sprint_id") or {}, ledgers.get("by_chat_id") or {}
        ledger = by_chat.get(chat.chat_id.lower())
        sid, s_head, t1_topic = cls._extractTurn1Topic(chat)
        if ledger is None and sid:
            ledger = by_sprint.get(sid.lower())
        if ledger is not None and not sid:
            sid = str(ledger.get("sprint_id") or "")

        path_hits = cls._countProjectHits(chat)
        m_pfx = cls.TITLE_PREFIX_RE.match(cur_title)
        raw_pfx = m_pfx.group(1).strip() if m_pfx else ""
        pfx_rem = m_pfx.group(2).strip() if m_pfx else cur_title
        m_code = TitleNormalizer.CODE_PREFIX_RE.match(raw_pfx)
        code_proj = TitleNormalizer.normScope(m_code.group(1)) if m_code else None

        auth_scope: Optional[str] = None
        basis = "fallback"
        if sid:
            auth_scope = cls._resolveSprintScope(sid, ledger, path_hits)
            if auth_scope:
                basis = "sprint_ledger" if ledger else "sprint_id"
        if auth_scope is None and code_proj in cls.WORKSPACE_SCOPES:
            auth_scope, basis = code_proj, "code_prefix"
        if auth_scope is None and path_hits:
            top_proj, top_score = max(path_hits.items(), key=lambda kv: kv[1])
            if top_score >= 4:
                auth_scope, basis = top_proj, "workspace_paths"

        scope, basis = (
            (auth_scope, basis)
            if auth_scope is not None
            else cls._inferFallbackScope(raw_pfx, cur_title, summary_sig, t1_topic)
        )
        ledger_title = str((ledger or {}).get("title") or "").strip()
        raw_outcome = (
            ledger_title or s_head or ("" if cls.GENERIC_TITLE_RE.match(pfx_rem) else pfx_rem)
            or str(summary_sig.get("one_sentence") or "") or t1_topic or "Session Notes"
        )
        return {
            "scope": scope, "authoritative": auth_scope is not None, "basis": basis,
            "sprint_id": sid, "raw_prefix": raw_pfx, "raw_outcome": raw_outcome,
        }

    @classmethod
    def _cleanOutcomeWords(
        cls, scope: str, raw_outcome: str, sprint_id: Optional[str]
    ) -> List[str]:
        """Sanitize raw outcome text and strip duplicate scope/sprint tokens."""
        txt = model.Chat.LEADING_TAG_STRIP_RE.sub("", str(raw_outcome or ""))
        for old, new in (("\x60", ""), ("\u2014", " "), ("\u2013", "-"), ("...", " ")):
            txt = txt.replace(old, new)
        txt = re.sub(r"^[#*\-\s]+", "", txt)
        m_in = cls.TITLE_PREFIX_RE.match(txt)
        if m_in and TitleNormalizer.normScope(m_in.group(1)) is not None:
            txt = m_in.group(2).strip()
        if sprint_id:
            pat = rf"^(?:#\s*)?Sprint\s+{re.escape(sprint_id)}\b[\s:\-]*"
            txt = re.sub(pat, "", txt, flags=re.IGNORECASE).strip()
        words = [w for w in re.split(r"\s+", txt) if w]
        if len(words) > 1:
            first_norm = TitleNormalizer.normScope(words[0].rstrip(":,-"))
            if words[0].rstrip(":,-").lower() == scope.lower() or first_norm == scope:
                words = words[1:]
        return words or ["Session"]

    @classmethod
    def _isCanonicalSprintTitle(cls, title: str) -> Optional[Tuple[str, str]]:
        """Return (proj, sprint_id) when title is canonical '<proj>: Sprint <id>'."""
        clean = str(title or "").strip()
        if not clean or "\x60" in clean or "\u2014" in clean or clean.startswith("["):
            return None
        m_can = cls.CANON_SPRINT_TITLE_RE.match(clean)
        if not m_can:
            return None
        proj, sid = m_can.group(1), m_can.group(2)
        if proj != "workspace" and TitleNormalizer.normScope(proj) not in cls.WORKSPACE_SCOPES:
            return None
        if not (any(ch.isdigit() or ch in "-_." for ch in sid) or (sid.isupper() and len(sid) >= 2)):
            return None
        return proj, sid

    @classmethod
    def buildCompactTitle(
        cls,
        scope: str,
        raw_outcome: str,
        sprint_id: Optional[str] = None,
        max_chars: int = DEFAULT_MAX_CHARS,
        date_label: Optional[str] = None,
    ) -> str:
        """Build a <=max_chars '{scope}: {outcome}' title without word cuts."""
        eff_scope = TitleNormalizer.normScope(scope) or str(scope).strip() or "Chat"
        base_out, _had_part, inline_lbl = TitleNormalizer.splitSeries(raw_outcome)
        eff_lbl = date_label if date_label is not None else inline_lbl
        if eff_lbl and not eff_lbl.startswith("("):
            eff_lbl = TitleNormalizer.formatDateLabel(eff_lbl) or eff_lbl
        words = cls._cleanOutcomeWords(eff_scope, base_out, sprint_id)
        if sprint_id and (not base_out.strip() or base_out.strip().lower() == f"sprint {sprint_id.lower()}"):
            return f"{eff_scope}: Sprint {sprint_id}"
        if sprint_id and len(f"{eff_scope}: Sprint {sprint_id}") > int(max_chars):
            return f"{eff_scope}: Sprint {sprint_id}"
        return TitleNormalizer.fitTitle(
            scope=eff_scope, words=words, sprint_id=sprint_id,
            date_label=eff_lbl, max_chars=max_chars,
        )

    def _detectAnomalies(
        self,
        cur_title: str,
        inferred: Mapping[str, Any],
        had_cur_part: bool,
    ) -> List[str]:
        """Classify title scope, series, length, and hygiene anomalies."""
        if self._isCanonicalSprintTitle(cur_title) is not None:
            return []
        scope = str(inferred["scope"])
        raw_pfx = str(inferred["raw_prefix"])
        norm_pfx = TitleNormalizer.normScope(raw_pfx)
        anomalies: List[str] = []
        if not cur_title or self.GENERIC_TITLE_RE.match(cur_title):
            anomalies.append("generic_title")
        elif not raw_pfx:
            anomalies.append("missing_scope")
        elif TitleNormalizer.CODE_PREFIX_RE.match(raw_pfx) or "/" in raw_pfx:
            anomalies.append("verbose_prefix")
        elif norm_pfx is None:
            anomalies.append("missing_scope")
        elif not TitleNormalizer.isCanonicalScope(raw_pfx):
            anomalies.append("mislabeled_scope")
        elif raw_pfx != scope and bool(inferred["authoritative"]):
            anomalies.append("mislabeled_scope")
        if had_cur_part:
            anomalies.append("opaque_series_suffix")
        if len(cur_title) > self.max_chars:
            anomalies.append("exceeds_max_chars")
        if "\x60" in cur_title or "\u2014" in cur_title or cur_title.startswith("["):
            anomalies.append("hygiene_violation")
        return anomalies

    def auditChat(
        self, chat: Any, ledgers: Optional[Mapping[str, Any]] = None
    ) -> Dict[str, Any]:
        """Audit a single Chat and return anomalies plus a compact title."""
        eff_ledgers = ledgers if ledgers is not None else self.loadSprintLedgers(self.paths)
        sum_sig = self.readSummarySignals(self.paths, chat.chat_id)
        cur_title = re.sub(r"\s+", " ", chat.title()).strip()
        inferred = self.inferScopeSprint(chat, eff_ledgers, sum_sig)
        canon_pair = self._isCanonicalSprintTitle(cur_title)
        scope = canon_pair[0] if canon_pair else str(inferred["scope"])
        sid = canon_pair[1] if canon_pair else inferred["sprint_id"]
        _b_cur, had_cur_part, cur_lbl = TitleNormalizer.splitSeries(cur_title)
        _b_raw, had_raw_part, raw_lbl = TitleNormalizer.splitSeries(str(inferred["raw_outcome"]))
        anomalies = self._detectAnomalies(cur_title, inferred, had_cur_part)

        if not anomalies:
            proposed = cur_title
        else:
            m_cur = self.TITLE_PREFIX_RE.match(cur_title)
            use_raw = (
                "mislabeled_scope" in anomalies or "generic_title" in anomalies
                or "missing_scope" in anomalies or not m_cur
            )
            seed = str(inferred["raw_outcome"]) if use_raw else m_cur.group(2).strip()
            want_dt = had_cur_part or (use_raw and had_raw_part)
            eff_dt = TitleNormalizer.formatDateLabel(chat) or cur_lbl or raw_lbl if want_dt else cur_lbl
            proposed = self.buildCompactTitle(
                scope=scope, raw_outcome=seed, sprint_id=sid, max_chars=self.max_chars, date_label=eff_dt,
            )
        return {
            "chat_id": chat.chat_id, "account": chat.account, "sprint_id": sid,
            "scope": scope, "basis": inferred["basis"], "current_title": cur_title,
            "proposed_title": proposed, "char_count": len(proposed),
            "anomalies": anomalies, "needs_update": bool(anomalies and proposed != cur_title),
        }

    def _applySingleUpdate(
        self,
        account: str,
        row: Mapping[str, Any],
        updated_at: str,
        touched_stores: Dict[str, Any],
        written_rels: List[str],
    ) -> None:
        """Persist an approved title update across mirror and Tier-2 JSON."""
        writer = workspace.AtomicFileWriter
        cid = str(row["chat_id"])
        new_title = str(row["proposed_title"])
        reason = ",".join(row.get("anomalies") or ("audit",))

        m_json = self.paths.chat_mirrors_dir(account) / cid / "chat.json"
        if m_json.is_file():
            m_chat = model.Chat.fromDict(json.loads(m_json.read_text(encoding="utf-8")))
            if m_chat.applyTitle(new_title, reason=reason, updated_at=updated_at):
                writer.write_json_atomic(m_json, m_chat.toDict())
                written_rels.append(self.paths.format_lexical_rel(m_json))

        istore = touched_stores.get(account) or store.IntermediaryStore(self.paths, account)
        i_path = istore.chatPath(cid)
        if i_path.is_file():
            i_chat = istore.loadChat(cid)
            if i_chat is not None and i_chat.applyTitle(new_title, reason=reason, updated_at=updated_at):
                writer.write_json_atomic(i_path, i_chat.toDict())
                touched_stores[account] = istore
                written_rels.append(self.paths.format_lexical_rel(i_path))

    def auditCatalog(
        self,
        account: Optional[str] = None,
        chat_ids: Optional[Sequence[str]] = None,
        apply: bool = False,
    ) -> Dict[str, Any]:
        """Audit archived chats newest-first and optionally apply updates."""
        accounts = ChatCatalog.discoverAccounts(self.paths, account=account)
        ledgers = self.loadSprintLedgers(self.paths)
        wanted_ids = (
            {ChatCatalog.normSelector(c) for c in chat_ids if str(c).strip()} if chat_ids else None
        )
        headers = HeaderCache.loadHeaders(self.paths, accounts, dedup_cross_account=(account is None))
        rows: List[Dict[str, Any]] = []
        by_anomaly: Dict[str, int] = {}
        touched_stores: Dict[str, Any] = {}
        written_rels: List[str] = []
        stamp = self.clock_fn()

        for hdr in headers:
            cid, acct = str(hdr["chat_id"]), str(hdr["account"])
            if wanted_ids is not None and not any(cid == w or cid.startswith(w) for w in wanted_ids):
                continue
            chat = HeaderCache.hydrateChat(self.paths, acct, cid)
            if chat is None:
                continue
            chat.account = acct
            audited = self.auditChat(chat, ledgers=ledgers)
            rows.append(audited)
            for anom in audited["anomalies"]:
                by_anomaly[anom] = by_anomaly.get(anom, 0) + 1
            if apply and audited["needs_update"]:
                self._applySingleUpdate(acct, audited, stamp, touched_stores, written_rels)

        if apply and touched_stores:
            for istore in touched_stores.values():
                istore.rebuildIndex()
                written_rels.append(self.paths.format_lexical_rel(istore.indexPath()))
            if accounts:
                HeaderCache.loadHeaders(self.paths, accounts)
                cache_p = HeaderCache.cachePath(self.paths)
                if cache_p.is_file():
                    written_rels.append(self.paths.format_lexical_rel(cache_p))

        changed = [r for r in rows if r["needs_update"]]
        return {
            "accounts": accounts, "max_chars": self.max_chars, "applied": bool(apply),
            "audited_count": len(rows), "needs_update_count": len(changed),
            "anomaly_counts": by_anomaly, "rows": rows,
            "written_rel_paths": list(dict.fromkeys(written_rels)),
        }

    @classmethod
    def formatReport(cls, report: Mapping[str, Any], limit: int = 50) -> str:
        """Render a <=80-col, zero-backtick, zero-em-dash title audit table."""
        mode_lbl = "APPLIED" if report.get("applied") else "DRY-RUN"
        anom_parts = [f"{k}={v}" for k, v in sorted((report.get("anomaly_counts") or {}).items())]
        anom_str = ", ".join(anom_parts) if anom_parts else "none"
        lines: List[str] = [
            f"=== QS Chat Title Audit [{mode_lbl}] (max {int(report['max_chars'])} chars) ===",
            f"  Audited  : {int(report['audited_count'])} chats | Updates: {int(report['needs_update_count'])}",
            f"  Anomalies: {anom_str}"[ : 80],
            "",
            "ChatID   | Proposed '<scope>: <outcome>' (<=48 chars)       | Was / Reason",
            "---------+--------------------------------------------------+------------------",
        ]
        changed = [r for r in (report.get("rows") or ()) if r.get("needs_update")]
        if not changed:
            lines.append("         (all audited chat titles satisfy compact scope-outcome invariants)")
        for row in changed[ : max(1, int(limit))]:
            cid8 = str(row["chat_id"])[ : 8]
            prop = str(row["proposed_title"])[ : 48]
            why = str((row.get("anomalies") or ["ok"])[0])[ : 16]
            lines.append(f"{cid8 :8s} | {prop :48s} | {why}")
        return "\n".join(
            ln.replace("\x60", "").replace("\u2014", "--").replace("\u2013", "-")[ : 80]
            for ln in lines
        )

    @classmethod
    def configureParser(cls, sub: Any) -> argparse.ArgumentParser:
        """Register the zero-CWD audit-titles subcommand on qs_takeout.py."""
        p_at = sub.add_parser(
            "audit-titles",
            help="Audit and compact chat titles into <=48-char '<scope>: <outcome>' format.",
        )
        p_at.add_argument("-a", "--account", default=None, metavar="ACCOUNT")
        p_at.add_argument("-c", "--chat", action="append", dest="chat_ids", default=None, metavar="CHAT_ID")
        p_at.add_argument("--max-chars", type=int, default=cls.DEFAULT_MAX_CHARS, metavar="N")
        p_at.add_argument("-n", "--limit", type=int, default=50, metavar="N")
        p_at.add_argument("--apply", action="store_true", help="Persist updated titles and title_history.")
        p_at.add_argument("--json", action="store_true", dest="as_json")
        p_at.add_argument("-o", "--output", default=None, metavar="PATH")
        return p_at

    @classmethod
    def runCli(
        cls,
        paths: Any,
        args: argparse.Namespace,
        clock_fn: Optional[Callable[[], str]] = None,
    ) -> int:
        """Execute audit-titles CLI subcommand and emit Output path receipts."""
        try:
            auditor = cls(paths=paths, max_chars=args.max_chars, clock_fn=clock_fn)
            res = auditor.auditCatalog(
                account=args.account, chat_ids=args.chat_ids, apply=bool(args.apply)
            )
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1

        rels = list(res.get("written_rel_paths") or [])
        if getattr(args, "output", None):
            out_path = Path(args.output).expanduser().resolve()
            out_rel = paths.format_lexical_rel(out_path)
            rels.append(out_rel)
            res["output_rel_path"] = out_rel
            txt = (
                json.dumps(res, indent=2, ensure_ascii=False) + "\n"
                if getattr(args, "as_json", False)
                else cls.formatReport(res, limit=args.limit) + "\n"
            )
            workspace.AtomicFileWriter.write_text_atomic(out_path, txt)

        if getattr(args, "as_json", False):
            print(json.dumps(res, indent=2, ensure_ascii=False))
            return 0

        print(cls.formatReport(res, limit=args.limit))
        dedup = list(dict.fromkeys(rels))
        if dedup:
            if len(dedup) <= 20:
                for rel in dedup:
                    print(f"  Output: {rel}")
            else:
                samples = ", ".join([*dedup[ : 3], dedup[-1]])
                print(
                    f"  Output pattern: qs/data/{paths.TIER2_DIR}/{qs.Paths.STREAM_GEMINI}/"
                    f"<acct>/chats/<shard>/<id>.json ({len(dedup)} files written; samples: {samples})"
                )
        return 0

    # Legacy snake_case 1-line compatibility aliases.
    load_sprint_ledgers = loadSprintLedgers
    read_summary_signals = readSummarySignals
    infer_scope_and_sprint = inferScopeSprint
    infer_scope_sprint = inferScopeSprint
    build_compact_title = buildCompactTitle
    audit_chat = auditChat
    audit_catalog = auditCatalog
    format_report = formatReport
    configure_subparser = configureParser
    configure_parser = configureParser
    run_cli = runCli
    _utc_now_iso = _utcNowIso
    _count_turn_project_hits = _countProjectHits
    _resolve_scope_from_sprint = _resolveSprintScope
    _extract_turn1_topic = _extractTurn1Topic
    _clean_outcome_words = _cleanOutcomeWords
    _apply_single_update = _applySingleUpdate
