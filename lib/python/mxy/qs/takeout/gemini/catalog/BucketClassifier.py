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
            if m_sp and proj_soft is None:
                proj_soft = m_sp.group(1).lower()
                proj_reasons.append(f"sprint_project:{proj_soft}")

        saw_hcip_file = saw_hcip_att = saw_prompt_dom = saw_ws = False
        for turn in getattr(chat, "turns", None) or ():
            for ef in getattr(turn.response, "emitted_files", None) or ():
                s_ef = str(ef or "").strip().lstrip("./")
                if s_ef.startswith(("hcip/", "hcip_sim/")):
                    saw_hcip_file = True
                else:
                    m_ef = _PROJECT_PATH_RE.match(s_ef)
                    if m_ef and proj_explicit is None:
                        proj_explicit = m_ef.group(1).lower()
                        proj_reasons.append(f"emitted_project:{proj_explicit}")
            for att_name in turn.prompt.attachmentNames():
                clean_att = _SIZE_SUFFIX_RE.sub("", str(att_name or "").strip()).lower()
                leaf = clean_att.rsplit("/", 1)[-1]
                if leaf.startswith("hcip") or "/hcip/" in clean_att or "/hcip_sim/" in clean_att:
                    saw_hcip_att = True
            clean_p = cls.stripBoilerplate(turn.prompt.markdown or "")
            if not saw_prompt_dom and _STRONG_HCIP_RE.search(clean_p):
                saw_prompt_dom = True
            if proj_soft is None:
                m_mod = _MXY_MOD_RE.search(clean_p)
                if m_mod:
                    proj_soft = m_mod.group(1).lower()
                    proj_reasons.append(f"module_ref:{proj_soft}")
            if not saw_ws and _WORKSPACE_HINT_RE.search(clean_p):
                saw_ws = True

        if saw_hcip_file:
            hcip_explicit.append("hcip_emitted_file")
        if saw_hcip_att:
            hcip_explicit.append("hcip_attachment")
        if _STRONG_HCIP_RE.search(title_str):
            hcip_domain.append("title_domain")
        if saw_prompt_dom:
            hcip_domain.append("prompt_domain")
        if not saw_ws and _WORKSPACE_HINT_RE.search(title_str):
            saw_ws = True

        return {
            "hcip_explicit": list(dict.fromkeys(hcip_explicit)),
            "hcip_domain": list(dict.fromkeys(hcip_domain)),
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

        if sig["hcip_explicit"]:
            topic_bucket = cls.BUCKET_HCIP
            topic_primary = cls.BUCKET_HCIP
            project = ""
            topic_reasons = hcip_all
        elif other_code:
            project = str(sig["proj_explicit"])
            topic_bucket = f"{cls.BUCKET_METAXY}:{project}"
            topic_primary = cls.BUCKET_METAXY
            topic_reasons = list(sig["proj_reasons"])
        elif sig["hcip_domain"]:
            topic_bucket = cls.BUCKET_HCIP
            topic_primary = cls.BUCKET_HCIP
            project = ""
            topic_reasons = hcip_all
        elif sig["proj_soft"] or sig["saw_workspace"]:
            project = str(sig["proj_soft"] or "workspace")
            topic_bucket = f"{cls.BUCKET_METAXY}:{project}"
            topic_primary = cls.BUCKET_METAXY
            topic_reasons = list(sig["proj_reasons"]) or ["workspace_signal"]
        else:
            project = ""
            topic_bucket = cls.BUCKET_PERSONAL
            topic_primary = cls.BUCKET_PERSONAL
            topic_reasons = ["default_personal"]

        is_sens = pv["tier"] == privacy.SensitivityClassifier.TIER_SENSITIVE
        bucket = cls.BUCKET_SENSITIVE if is_sens else topic_bucket
        primary = cls.BUCKET_SENSITIVE if is_sens else topic_primary
        reasons = (
            list(pv.get("reasons") or ["sensitive_floor"]) if is_sens else topic_reasons
        )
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
