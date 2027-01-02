"""4-bucket archived chat classifier honoring sensitivity taint floors."""

import argparse
import json
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .ChatCatalog import ChatCatalog
from .HeaderCache import HeaderCache
from .TitleAuditor import TitleAuditor
from mxy.core import log  # TextTable
from mxy.qs import privacy  # SensitivityClassifier

_FENCE_RE = re.compile(r"^(?:\x60{3,}|~{3,})")
_DISC_OPEN_RE = re.compile(r"^\[(?:READ|PROBE)(?::[^\]]+)?\]\s*$", re.IGNORECASE)
_DISC_CLOSE_RE = re.compile(r"^\[/(?:READ|PROBE)(?::[^\]]+)?\]\s*$", re.IGNORECASE)
_PACK_START_RE = re.compile(
    r"^(?:#\s*METACLAW\s+(?:MULTI-FILE|DISCOVERY)\s+PACK\b|={24,}\s*$)"
)
_SKIP_PROMPT_LINE_RE = re.compile(
    r"^(?:\[WMC-KV\b|\[WMC-FILE-PAD\b|\[KV-ACK:|-\s*Attached\s+pack:|\U0001f4ca\s*Context\s+Telemetry)"
)
_SIZE_SUFFIX_RE = re.compile(
    r"\s*\(\d+(?:\.\d+)?\s*(?:B|KB|MB|GB)\)\s*$", re.IGNORECASE
)
_HCIP_PREFIX_RE = re.compile(
    r"^\s*(?:\[|\()?(hcip|hcip_sim)(?:\]|\))?\s*[:|-]\s*", re.IGNORECASE
)
_STRONG_HCIP_RE = re.compile(
    r"(?:\bhcip\b|\bhcip_sim\b|hays\s+community\s+innovation\s+park"
    r"|hays\s+ag-energy|southern\s+alberta\s+compute|holst\s+ventures"
    r"|800\s*vdc|venlo\s+greenhouse|50\s*\u00b0?c\s+waste[-\s]+heat"
    r"|behind[-\s]+the[-\s]+meter\s+microgrid|brid\s+turnout|feeder\s+421s"
    r"|se[\s-]30[\s-]13[\s-]14|vera\s+rubin\s+nvl72|ag[-\s]*compute|agrivoltaic)",
    re.IGNORECASE,
)
_METAXY_PROJECTS = (
    "qs", "core", "tasks", "chatx", "agent", "audio", "audiox", "mail",
    "finance", "metafin", "media", "metamedia", "hays75", "hays", "rfq",
    "food", "learn", "node", "trawler", "gemx", "hodo", "todo",
    "compactorx", "common", "config", "metaclaw", "metaxy",
)
_PROJ_ALT = "|".join(_METAXY_PROJECTS)
_PROJECT_PREFIX_RE = re.compile(
    rf"^\s*(?:\[|\()?({_PROJ_ALT})(?:\]|\))?\s*[:|-]\s*", re.IGNORECASE
)
_PROJECT_PATH_RE = re.compile(rf"^({_PROJ_ALT})/", re.IGNORECASE)
_MXY_MOD_RE = re.compile(rf"\b(?:mxy|wmc)\.({_PROJ_ALT})\b", re.IGNORECASE)
_SPRINT_PROJ_RE = re.compile(rf"^({_PROJ_ALT})[-_]", re.IGNORECASE)
_WORKSPACE_HINT_RE = re.compile(
    r"(?:\b(?:metaclaw|metaxy|gemx|hodo-serve|chatx)\b"
    r"|AGENTS\.md|SPRINTS_BACKLOG\.md|WORKSPACE_INTERFACE\.md)",
    re.IGNORECASE,
)


class BucketClassifier:
    """Tags archived chats into hcip, metaxy:<project>, personal, or sensitive."""

    BUCKET_HCIP = "hcip"
    BUCKET_METAXY = "metaxy"
    BUCKET_PERSONAL = "personal"
    BUCKET_SENSITIVE = "sensitive"
    PRIMARY_BUCKETS = (
        BUCKET_HCIP,
        BUCKET_METAXY,
        BUCKET_PERSONAL,
        BUCKET_SENSITIVE,
    )
    CLASSIFIER_VERSION = 2
    _PACK_MARKER_RE = re.compile(
        r"#\s*METACLAW\s+(?:MULTI-FILE|DISCOVERY)\s+PACK\b", re.IGNORECASE
    )
    _PACK_PAYLOAD_RE = re.compile(
        r"^(?:#\s*METACLAW\s+(?:MULTI-FILE|DISCOVERY)\s+PACK\b"
        r"|={24,}\s*$"
        r"|FILE:\s+\S+"
        r"|###\s*(?:SPRINT\s+TURN-0\s+DISCOVERY|\[READ\]\s*\+\s*\[PROBE\]"
        r"|\[READ\]\s+Workspace\s+File|\[PROBE\]\s+Execution"
        r"|Collaborator\s*&\s*1:1\s+Test\s+Trailer))",
        re.IGNORECASE,
    )
    _DISC_INLINE_RE = re.compile(
        r"\[(?:READ|PROBE)(?::[^\]]+)?\].*?\[/(?:READ|PROBE)(?::[^\]]+)?\]",
        re.IGNORECASE,
    )
    _DISC_SINGLE_RE = re.compile(
        r"^\[(?:READ|PROBE)(?::[^\]]+)?\]\s+\S+", re.IGNORECASE
    )
    _GENERIC_PACK_ATT_RE = re.compile(
        r"(?:^discovery_t\d+_|(?:^|[_-])(?:pack|bundle|bundle_all|discovery|manifest)(?:[_-][^/]*)?\.txt$)",
        re.IGNORECASE,
    )
    _PHYSICAL_HCIP_RE = re.compile(
        r"(?:hays\s+community\s+innovation\s+park|hays\s+ag-energy"
        r"|southern\s+alberta\s+compute|holst\s+ventures|800\s*vdc"
        r"|venlo\s+greenhouse|50\s*\u00b0?c\s+waste[-\s]+heat"
        r"|behind[-\s]+the[-\s]+meter\s+microgrid|brid\s+turnout|feeder\s+421s"
        r"|se[\s-]30[\s-]13[\s-]14|vera\s+rubin\s+nvl72|ag[-\s]*compute|agrivoltaic)",
        re.IGNORECASE,
    )
    _PROJ_HINT_RULES: Tuple[Tuple[str, re.Pattern[str]], ...] = (
        (
            "agent",
            re.compile(
                r"\b(?:meta\s*\(\s*agent\s*\)|metaagent|openclaw|agent[-_]s\d+[a-z]?)\b",
                re.IGNORECASE,
            ),
        ),
        (
            "chatx",
            re.compile(
                r"\b(?:mission\s+control|gemx|chelax|hodo[-_]serve|chatx|mc[-_][a-z0-9][a-z0-9_-]*)\b",
                re.IGNORECASE,
            ),
        ),
        (
            "workspace",
            re.compile(
                r"\b(?:repo\s+split|monorepo(?:\s+split)?|workspace\s+(?:split|layout|hygiene|sync|audit|router))\b",
                re.IGNORECASE,
            ),
        ),
    )
    _SPRINT_STUB_RE = re.compile(
        r"(?:authoritative\s+sprint_id\s*:|###\s*AUTO-SPRINT\s+BATCH\b"
        r"|###\s*SPRINT\s+TURN-0\s+DISCOVERY\b"
        r"|^\s*#\s*Sprint\s+[A-Za-z0-9][A-Za-z0-9_.-]{1,20}\s*:"
        r"|\bTurn-1\s+Recon\b|\bexecute\s+a\s+YOLO\s+(?:\w+\s+)?sprint\b"
        r"|\bstart_sprint_discovery\b)",
        re.IGNORECASE | re.MULTILINE,
    )
    _STUB_RESP_RE = re.compile(
        r"^\s*\[(?:READ|PROBE|SPRINT)\]\s*$", re.IGNORECASE | re.MULTILINE
    )

    @classmethod
    def stripBoilerplate(cls, prompt_md: str) -> str:
        """Strip attached packs, discovery blocks, and code fences from prompt."""
        kept: List[str] = []
        in_fence = in_disc = False
        for raw_ln in (prompt_md or "").splitlines():
            s = raw_ln.strip()
            if cls._PACK_MARKER_RE.search(s):
                break
            if not in_fence and cls._PACK_PAYLOAD_RE.match(s):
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
            s = cls._DISC_INLINE_RE.sub("", s).strip()
            if not s or cls._DISC_SINGLE_RE.match(s) or _SKIP_PROMPT_LINE_RE.match(s):
                continue
            kept.append(s)
        return "\n".join(kept)

    @classmethod
    def _detectProjectHint(cls, text: str) -> Optional[str]:
        """Match Meta(Agent), Mission Control, or Repo Split project hints."""
        if not text:
            return None
        for proj, pat in cls._PROJ_HINT_RULES:
            if pat.search(text):
                return proj
        return None

    @classmethod
    def _isHcipAttachment(cls, raw_name: str) -> bool:
        """Return True for dedicated HCIP attachments excluding generic packs."""
        clean_att = _SIZE_SUFFIX_RE.sub("", str(raw_name or "").strip()).lower()
        leaf = clean_att.rsplit("/", 1)[-1]
        if not leaf or cls._GENERIC_PACK_ATT_RE.search(leaf):
            return False
        return (
            leaf.startswith("hcip")
            or "/hcip/" in clean_att
            or "/hcip_sim/" in clean_att
        )

    @classmethod
    def isSprintStub(cls, chat: Any) -> bool:
        """Return True for <=1-turn automated sprint or discovery stubs."""
        turns = list(getattr(chat, "turns", None) or ())
        if len(turns) > 1:
            return False
        sp_id = str(getattr(chat, "sprint_id", "") or "").strip()
        if not turns:
            return bool(sp_id)
        if sp_id:
            return True
        title = str(chat.title() or "")
        t0 = turns[0]
        p_raw = str(getattr(t0.prompt, "markdown", "") or "")
        r_raw = str(getattr(t0.response, "markdown", "") or "")
        if cls._SPRINT_STUB_RE.search(title) or cls._SPRINT_STUB_RE.search(p_raw):
            return True
        if cls._STUB_RESP_RE.search(r_raw):
            return True
        if cls._PACK_MARKER_RE.search(p_raw) and len(cls.stripBoilerplate(p_raw)) < 120:
            return True
        return False

    @classmethod
    def _scanTurns(
        cls, chat: Any, proj_explicit: Optional[str], proj_soft: Optional[str],
        proj_reasons: List[str],
    ) -> Dict[str, Any]:
        """Scan chat turns for emitted files, attachments, and stripped prose."""
        saw_file = saw_att = saw_dom = saw_phys = saw_ws = False
        for turn in getattr(chat, "turns", None) or ():
            for ef in getattr(turn.response, "emitted_files", None) or ():
                s_ef = str(ef or "").strip().lstrip("./")
                if s_ef.startswith(("hcip/", "hcip_sim/")):
                    saw_file = True
                else:
                    m_ef = _PROJECT_PATH_RE.match(s_ef)
                    if m_ef and proj_explicit is None:
                        proj_explicit = m_ef.group(1).lower()
                        proj_reasons.append(f"emitted_project:{proj_explicit}")
            for att_name in turn.prompt.attachmentNames():
                if cls._isHcipAttachment(att_name):
                    saw_att = True
            clean_p = cls.stripBoilerplate(turn.prompt.markdown or "")
            if not saw_dom and _STRONG_HCIP_RE.search(clean_p):
                saw_dom = True
            if not saw_phys and cls._PHYSICAL_HCIP_RE.search(clean_p):
                saw_phys = True
            if proj_soft is None:
                m_mod = _MXY_MOD_RE.search(clean_p)
                hint = m_mod.group(1).lower() if m_mod else cls._detectProjectHint(clean_p)
                if hint:
                    proj_soft = hint
                    proj_reasons.append(f"prompt_project:{hint}")
            if not saw_ws and _WORKSPACE_HINT_RE.search(clean_p):
                saw_ws = True
        return {
            "proj_explicit": proj_explicit, "proj_soft": proj_soft,
            "saw_file": saw_file, "saw_att": saw_att, "saw_dom": saw_dom,
            "saw_phys": saw_phys, "saw_ws": saw_ws,
        }

    @staticmethod
    def _privacyVerdict(chat: Any, paths: Optional[Any]) -> Dict[str, Any]:
        """Evaluate chat and all turns through SensitivityClassifier."""
        clf_cls = privacy.SensitivityClassifier
        clf = clf_cls.fromPaths(paths) if paths is not None else clf_cls()
        acct = str(getattr(chat, "account", "") or "")
        turns = [
            {
                "prompt_markdown": str(getattr(t.prompt, "markdown", "") or ""),
                "response_markdown": str(getattr(t.response, "markdown", "") or ""),
            }
            for t in (getattr(chat, "turns", None) or ())
        ]
        return clf.classifyChat(
            {"title": str(chat.title() or ""), "account": acct, "turns": turns},
            stream="gemini",
            scope=acct,
        )

    @classmethod
    def _readSidecarTags(
        cls, paths: Optional[Any], chat_id: str
    ) -> Tuple[List[str], Optional[str]]:
        """Collect HCIP tags and optional Metaxy project scope from analysis."""
        if paths is None:
            return [], None
        hits: List[str] = []
        proj: Optional[str] = None
        meta_p = paths.chatAnalysisDir(chat_id) / "item_meta.json"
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
                elif sc in _METAXY_PROJECTS:
                    proj = sc
        sig = TitleAuditor.readSummarySignals(paths, chat_id)
        scopes = {str(s).strip().lower() for s in (sig.get("scopes") or ())}
        if scopes & {"hcip", "hcip_sim"}:
            hits.append("analysis_scope_tag")
        elif proj is None:
            for sc in sorted(scopes):
                if sc in _METAXY_PROJECTS:
                    proj = sc
                    break
        return hits, proj

    @classmethod
    def _collectSignals(
        cls, chat: Any, paths: Optional[Any]
    ) -> Dict[str, Any]:
        """Extract HCIP and Metaxy project signals from title, turns, and sidecars."""
        title_str = str(chat.title() or "").strip()
        hcip_explicit: List[str] = []
        hcip_domain: List[str] = []
        hcip_physical: List[str] = []
        proj_explicit: Optional[str] = None
        proj_soft: Optional[str] = None
        proj_reasons: List[str] = []

        raw_tags = {str(t).strip().lower() for t in (getattr(chat, "tags", None) or ())}
        if raw_tags & {"hcip", "hcip_sim"}:
            hcip_explicit.append("chat_tag")
        if _HCIP_PREFIX_RE.match(title_str):
            hcip_explicit.append("title_scope_tag")
        m_pre = _PROJECT_PREFIX_RE.match(title_str)
        if m_pre:
            proj_explicit = m_pre.group(1).lower()
            proj_reasons.append(f"title_project:{proj_explicit}")
        elif not hcip_explicit:
            t_hint = cls._detectProjectHint(title_str)
            if t_hint:
                proj_explicit = t_hint
                proj_reasons.append(f"title_hint:{t_hint}")

        side_hits, side_proj = cls._readSidecarTags(paths, chat.chat_id)
        hcip_explicit.extend(side_hits)
        if side_proj and proj_explicit is None:
            proj_explicit = side_proj
            proj_reasons.append(f"sidecar_project:{side_proj}")

        sp_id = str(getattr(chat, "sprint_id", "") or "").strip()
        if sp_id.lower().startswith("hcip"):
            hcip_explicit.append("hcip_sprint_id")
        elif sp_id:
            m_sp = _SPRINT_PROJ_RE.match(sp_id)
            sp_hint = m_sp.group(1).lower() if m_sp else cls._detectProjectHint(sp_id)
            if sp_hint and proj_soft is None:
                proj_soft = sp_hint
                proj_reasons.append(f"sprint_project:{sp_hint}")

        turn_sig = cls._scanTurns(chat, proj_explicit, proj_soft, proj_reasons)
        proj_explicit = turn_sig["proj_explicit"]
        proj_soft = turn_sig["proj_soft"]
        saw_ws = bool(turn_sig["saw_ws"] or _WORKSPACE_HINT_RE.search(title_str))
        if turn_sig["saw_file"]:
            hcip_explicit.append("hcip_emitted_file")
        if turn_sig["saw_att"]:
            hcip_explicit.append("hcip_attachment")
        if _STRONG_HCIP_RE.search(title_str):
            hcip_domain.append("title_domain")
        if cls._PHYSICAL_HCIP_RE.search(title_str):
            hcip_physical.append("title_physical")
        if turn_sig["saw_dom"]:
            hcip_domain.append("prompt_domain")
        if turn_sig["saw_phys"]:
            hcip_physical.append("prompt_physical")

        return {
            "hcip_explicit": list(dict.fromkeys(hcip_explicit)),
            "hcip_domain": list(dict.fromkeys(hcip_domain)),
            "hcip_physical": list(dict.fromkeys(hcip_physical)),
            "proj_explicit": proj_explicit,
            "proj_soft": proj_soft,
            "proj_reasons": list(dict.fromkeys(proj_reasons)),
            "saw_workspace": saw_ws,
        }

    @classmethod
    def classifyChat(
        cls, chat: Any, paths: Optional[Any] = None
    ) -> Dict[str, Any]:
        """Classify one Chat into sensitive, hcip, metaxy:<project>, or personal."""
        pv = cls._privacyVerdict(chat, paths)
        sig = cls._collectSignals(chat, paths)
        hcip_all = list(dict.fromkeys([*sig["hcip_explicit"], *sig["hcip_domain"]]))
        other_code = bool(sig["proj_explicit"]) and not bool(sig["hcip_explicit"])
        has_metaxy = bool(sig["proj_soft"] or sig["saw_workspace"])

        if sig["hcip_explicit"]:
            topic_bucket = topic_primary = cls.BUCKET_HCIP
            project, topic_reasons = "", hcip_all
        elif other_code:
            project = str(sig["proj_explicit"])
            topic_bucket = f"{cls.BUCKET_METAXY}:{project}"
            topic_primary = cls.BUCKET_METAXY
            topic_reasons = list(sig["proj_reasons"])
        elif sig["hcip_physical"]:
            topic_bucket = topic_primary = cls.BUCKET_HCIP
            project, topic_reasons = "", hcip_all
        elif has_metaxy:
            project = str(sig["proj_soft"] or "workspace")
            topic_bucket = f"{cls.BUCKET_METAXY}:{project}"
            topic_primary = cls.BUCKET_METAXY
            topic_reasons = list(sig["proj_reasons"]) or ["workspace_signal"]
        elif sig["hcip_domain"]:
            topic_bucket = topic_primary = cls.BUCKET_HCIP
            project, topic_reasons = "", hcip_all
        else:
            project = ""
            topic_bucket = topic_primary = cls.BUCKET_PERSONAL
            topic_reasons = ["default_personal"]

        is_sens = pv["tier"] == privacy.SensitivityClassifier.TIER_SENSITIVE
        bucket = cls.BUCKET_SENSITIVE if is_sens else topic_bucket
        primary = cls.BUCKET_SENSITIVE if is_sens else topic_primary
        reasons = list(pv.get("reasons") or ["sensitive_floor"]) if is_sens else topic_reasons
        return {
            "chat_id": str(chat.chat_id),
            "account": str(getattr(chat, "account", "") or ""),
            "title": str(chat.title() or "").replace("\x60", ""),
            "turn_count": len(getattr(chat, "turns", None) or ()),
            "bucket": bucket,
            "primary_bucket": primary,
            "topic_bucket": topic_bucket,
            "project": project,
            "is_sensitive": is_sens,
            "is_sprint_stub": cls.isSprintStub(chat),
            "privacy_tier": str(pv["tier"]),
            "privacy_facets": list(pv.get("facets") or ()),
            "hcip_reasons": hcip_all,
            "is_other_code_project": other_code,
            "reasons": reasons,
        }

    @classmethod
    def classifyBucket(cls, chat: Any, paths: Optional[Any] = None) -> str:
        """Return canonical 4-bucket tag string for one Chat."""
        return str(cls.classifyChat(chat, paths=paths)["bucket"])

    @classmethod
    def classifyCatalog(
        cls,
        paths: Any,
        account: Optional[str] = None,
        *,
        bucket: Optional[str] = None,
        limit: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Classify all archived chats for account and tally 4-bucket counts."""
        from mxy.qs.takeout.gemini import digest  # TranscriptExporter

        accounts = ChatCatalog.discoverAccounts(paths, account=account)
        raw_hdrs = HeaderCache.loadHeaders(
            paths, accounts, dedup_cross_account=False
        )
        chats = digest.TranscriptExporter._loadCatalogChats(
            paths, accounts, dedup=(account is None), raw_headers=raw_hdrs
        )
        primary_counts: Dict[str, int] = {k: 0 for k in cls.PRIMARY_BUCKETS}
        bucket_counts: Dict[str, int] = {}
        items: List[Dict[str, Any]] = []
        want = str(bucket or "").strip().lower()

        for chat in chats:
            rec = cls.classifyChat(chat, paths=paths)
            pb = rec["primary_bucket"]
            b = rec["bucket"]
            primary_counts[pb] = primary_counts.get(pb, 0) + 1
            bucket_counts[b] = bucket_counts.get(b, 0) + 1
            if want and want not in (b.lower(), pb.lower()):
                continue
            items.append(rec)

        items.sort(key=lambda r: (r["primary_bucket"], r["bucket"], r["chat_id"]))
        if limit is not None and limit >= 0:
            items = items[:limit]
        return {
            "accounts": accounts,
            "total_chats": len(chats),
            "matched_count": len(items),
            "bucket_filter": want or None,
            "primary_counts": primary_counts,
            "bucket_counts": dict(sorted(bucket_counts.items())),
            "items": items,
        }

    @classmethod
    def formatReport(
        cls, result: Mapping[str, Any], max_width: int = 80
    ) -> str:
        """Render <=80-column 4-bucket summary and TextTable with zero backticks."""
        pc = result.get("primary_counts") or {}
        lines: List[str] = [
            f"[CHAT-CLASSIFY] Total={result.get('total_chats', 0)} | "
            f"hcip={pc.get('hcip', 0)} metaxy={pc.get('metaxy', 0)} "
            f"personal={pc.get('personal', 0)} sensitive={pc.get('sensitive', 0)}"
        ]
        items = list(result.get("items") or ())
        if items:
            tbl = log.TextTable(
                [
                    {"key": "bucket", "label": "BUCKET", "width": 16, "align": "left"},
                    {"key": "id", "label": "CHAT_ID", "width": 10, "align": "left"},
                    {"key": "turns", "label": "T", "width": 3, "align": "right"},
                    {"key": "title", "label": "TITLE", "width": max(16, max_width - 37), "align": "left"},
                ],
                title=f"Classified Chats ({len(items)})",
                max_width=max_width,
            )
            rows = [
                {
                    "bucket": str(it.get("bucket") or ""),
                    "id": str(it.get("chat_id") or "")[:10],
                    "turns": int(it.get("turn_count") or 0),
                    "title": str(it.get("title") or "").replace("\x60", ""),
                }
                for it in items
            ]
            lines.append(tbl.render(rows))
        return "\n".join(lines)

    @classmethod
    def configureParser(cls, sub: Any) -> argparse.ArgumentParser:
        """Register qs chat classify audit subcommand parser."""
        p = sub.add_parser(
            "classify",
            help="Audit 4-bucket chat classification (hcip, metaxy:<proj>, personal, sensitive).",
        )
        p.add_argument("-a", "--account", default=None, metavar="ACCOUNT")
        p.add_argument(
            "-b",
            "--bucket",
            default=None,
            metavar="BUCKET",
            help="Filter by bucket (hcip, metaxy, metaxy:<project>, personal, sensitive).",
        )
        p.add_argument("-n", "--limit", type=int, default=50, metavar="N")
        p.add_argument("--json", action="store_true", dest="as_json")
        return p

    @classmethod
    def runCli(cls, paths: Any, args: argparse.Namespace) -> int:
        """Execute qs chat classify audit and print TextTable or JSON."""
        res = cls.classifyCatalog(
            paths=paths,
            account=getattr(args, "account", None),
            bucket=getattr(args, "bucket", None),
            limit=getattr(args, "limit", 50),
        )
        if bool(getattr(args, "as_json", False)):
            print(json.dumps(res, indent=2, ensure_ascii=False))
        else:
            print(cls.formatReport(res))
        return 0
