"""Centralized chat ID, prefix, hex-suffix, and sprint-ID selector resolver."""

import json
from pathlib import Path
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from .HeaderCache import HeaderCache
from mxy import qs  # Paths


class ChatSelector:
    """Resolves exact IDs, prefixes, >=6-char hex suffixes, and sprint IDs."""

    MIN_HEX_SUFFIX_LEN = 6
    HEX_SUFFIX_RE = re.compile(r"^[0-9a-f]{6,64}$")
    ID_TOKEN_RE = re.compile(r"^[a-z0-9_-]{6,64}$")
    RESERVED_INTER_DIRS = frozenset({"chats", "days", "events", "chat_mirrors"})
    APP_SCOPE_RE = re.compile(
        r"(?:(?:https?://)?gemini\.google\.com/(?:u/\d+/)?app/"
        r"|(?:^|/)(?:u/\d+/)?app/|@chat:)([A-Za-z0-9_-]{4,64})",
        re.IGNORECASE,
    )

    @classmethod
    def discoverAccounts(
        cls,
        paths: Any,
        account: Optional[str] = None,
        reserved_dirs: Optional[Set[str] | frozenset[str]] = None,
    ) -> List[str]:
        """Discover sorted account slugs across Takeout, Tier-2, and mirrors."""
        if account is not None and str(account).strip():
            return [str(account).strip()]
        reserved = reserved_dirs if reserved_dirs is not None else cls.RESERVED_INTER_DIRS
        found: List[str] = list(paths.discover_accounts())
        inter_base = paths.streamDir(qs.Paths.STREAM_GEMINI)
        if inter_base.is_dir():
            for child in sorted(inter_base.iterdir(), key=lambda p: p.name):
                is_valid = (
                    child.is_dir()
                    and not child.name.startswith((".", "_"))
                    and child.name not in reserved
                )
                if is_valid and child.name not in found:
                    found.append(child.name)
        probe_m = paths.chat_mirrors_dir("__acct_probe__")
        if probe_m.name == "__acct_probe__" and probe_m.parent.is_dir():
            for child in sorted(probe_m.parent.iterdir(), key=lambda p: p.name):
                if (
                    child.is_dir()
                    and not child.name.startswith((".", "_"))
                    and child.name not in found
                ):
                    found.append(child.name)
        return found

    @classmethod
    def normSelector(cls, raw_selector: Any) -> str:
        """Normalize URL, /app/ scope, @chat: prefix, and #TurnK anchor."""
        base = str(raw_selector or "").strip().split("#", 1)[0].strip()
        if base.lower().startswith("@chat:"):
            base = base[6 : ].strip()
        m_app = cls.APP_SCOPE_RE.search(base)
        if m_app:
            return m_app.group(1).lower()
        return base.lower()

    @classmethod
    def extractScopeId(cls, raw_val: Any) -> Optional[str]:
        """Extract normalized chat token from URL, /u/N/app/ scope, or ID."""
        if not isinstance(raw_val, str) or not raw_val.strip():
            return None
        val = raw_val.strip().split("#", 1)[0].strip()
        m_app = cls.APP_SCOPE_RE.search(val)
        if m_app:
            return m_app.group(1).lower()
        norm = cls.normSelector(val)
        return norm if cls.ID_TOKEN_RE.fullmatch(norm) else None

    @classmethod
    def parseSelectors(cls, raw_tokens: Optional[Sequence[Any]]) -> List[str]:
        """Split space- and comma-delimited selectors into unique tokens."""
        ordered: List[str] = []
        for token in raw_tokens or ():
            for piece in re.split(r"[\s,]+", str(token or "").strip()):
                if not piece:
                    continue
                norm = cls.normSelector(piece)
                if norm and norm not in ordered:
                    ordered.append(norm)
        return ordered

    @staticmethod
    def headerRankKey(hdr: Mapping[str, Any]) -> Tuple[bool, float, int, float, str]:
        """Rank headers preferring primary named accounts, epoch, and turns."""
        acct = str(hdr.get("account") or "")
        named = not (acct in ("default", "") or acct.startswith(("u_", "gaia_")))
        return (
            named,
            float(hdr.get("sort_epoch") or 0.0),
            int(hdr.get("turn_count") or 0),
            float(hdr.get("json_mtime") or 0.0),
            str(hdr.get("chat_id") or ""),
        )

    @classmethod
    def groupHeaders(
        cls, raw_headers: Sequence[Mapping[str, Any]]
    ) -> Tuple[List[Dict[str, Any]], Dict[str, List[Dict[str, Any]]]]:
        """Group headers by chat_id and return (newest_leads, groups_map)."""
        by_grp: Dict[str, List[Dict[str, Any]]] = {}
        for hdr in raw_headers:
            cid = str(hdr.get("chat_id") or "").strip().lower()
            if cid:
                by_grp.setdefault(cid, []).append(dict(hdr))
        for grp in by_grp.values():
            grp.sort(key=cls.headerRankKey, reverse=True)
        leads = sorted(
            (grp[0] for grp in by_grp.values()),
            key=lambda h: (
                float(h.get("sort_epoch") or 0.0),
                float(h.get("json_mtime") or 0.0),
                str(h.get("last_turn_at") or ""),
                str(h.get("chat_id") or ""),
            ),
            reverse=True,
        )
        return leads, by_grp

    @classmethod
    def _parseLedgerFile(cls, ledger_path: Path) -> Optional[Dict[str, Any]]:
        """Parse one read-only tasks/data/sprints/*.json ledger dictionary."""
        try:
            raw = json.loads(ledger_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return None
        if not isinstance(raw, Mapping):
            return None
        sid = str(raw.get("sprint_id") or ledger_path.stem).strip()
        batches = raw.get("batches")
        b_list = (
            list(batches)
            if isinstance(batches, Sequence) and not isinstance(batches, (str, bytes))
            else []
        )
        created_at = str(raw.get("created_at") or "").strip()
        started_at = str(raw.get("started_at") or created_at).strip()
        completed_at = str(raw.get("completed_at") or "").strip()
        stamps = [completed_at, str(raw.get("updated_at") or "").strip(), started_at]
        cands: List[Any] = [
            raw.get("chat_scope"),
            raw.get("chat_id"),
            raw.get("sprint_chat_id"),
            raw.get("worker_chat_id"),
            raw.get("active_chat_scope"),
        ]
        for b_item in b_list:
            if isinstance(b_item, Mapping):
                cands.extend((b_item.get("chat_id"), b_item.get("chat_scope")))
                stamps.extend(
                    str(ew["written_at"])
                    for ew in (b_item.get("external_writes") or ())
                    if isinstance(ew, Mapping) and ew.get("written_at")
                )
        chat_ids: List[str] = []
        for cand in cands:
            cid = cls.extractScopeId(cand)
            if cid and cid not in chat_ids:
                chat_ids.append(cid)
        return {
            "sprint_id": sid,
            "stem": ledger_path.stem,
            "title": str(raw.get("title") or "").strip(),
            "status": str(raw.get("status") or raw.get("state") or "UNKNOWN").strip().upper(),
            "planned_batches": len(b_list),
            "started_at": started_at,
            "created_at": created_at,
            "completed_at": completed_at,
            "chat_ids": chat_ids,
            "latest_iso": max(stamps) if stamps else "",
            "mtime": round(ledger_path.stat().st_mtime, 3),
            "ledger_rel": f"tasks/data/sprints/{ledger_path.name}",
        }

    @classmethod
    def loadSprintMap(cls, paths: Any) -> Dict[str, Any]:
        """Load active and completed sprint ledgers sorted newest-first."""
        sprints_dir = paths.projects_root / "tasks" / "data" / "sprints"
        rows: List[Dict[str, Any]] = []
        if sprints_dir.is_dir():
            for p in sorted(sprints_dir.glob("*.json"), key=lambda item: item.name):
                if p.is_file():
                    parsed = cls._parseLedgerFile(p)
                    if parsed is not None:
                        rows.append(parsed)
        rows.sort(key=lambda r: (r["latest_iso"], r["mtime"], r["sprint_id"]), reverse=True)
        by_sprint: Dict[str, Dict[str, Any]] = {}
        by_sprint_rows: Dict[str, List[Dict[str, Any]]] = {}
        by_chat: Dict[str, Dict[str, Any]] = {}
        for row in rows:
            keys = {row["sprint_id"].lower(), row["stem"].lower()}
            if row["stem"].lower().startswith("sprint_"):
                keys.add(row["stem"][7 : ].lower())
            for key in keys:
                if key:
                    by_sprint.setdefault(key, row)
                    by_sprint_rows.setdefault(key, []).append(row)
            for cid in row["chat_ids"]:
                by_chat.setdefault(cid, row)
        return {
            "ledgers": rows,
            "by_sprint_id": by_sprint,
            "by_sprint_rows": by_sprint_rows,
            "by_chat_id": by_chat,
        }

    @classmethod
    def _matchPoolId(
        cls, norm_sel: str, raw_label: str, cid_set: Set[str]
    ) -> Optional[str]:
        """Match exact chat_id, unique prefix, or unique >=6-char hex suffix."""
        if not norm_sel:
            return None
        if norm_sel in cid_set:
            return norm_sel
        pref = sorted(cid for cid in cid_set if cid.startswith(norm_sel))
        if len(pref) == 1:
            return pref[0]
        if len(pref) > 1:
            raise ValueError(
                f"Ambiguous chat prefix {raw_label!r} ({', '.join(pref[ : 4])})."
            )
        if len(norm_sel) >= cls.MIN_HEX_SUFFIX_LEN and cls.HEX_SUFFIX_RE.fullmatch(
            norm_sel
        ):
            suff = sorted(cid for cid in cid_set if cid.endswith(norm_sel))
            if len(suff) == 1:
                return suff[0]
            if len(suff) > 1:
                raise ValueError(
                    f"Ambiguous chat suffix {raw_label!r} ({', '.join(suff[ : 4])})."
                )
        return None

    @classmethod
    def _matchSprintId(
        cls,
        norm_sel: str,
        lead_headers: Sequence[Mapping[str, Any]],
        cid_set: Set[str],
        sprint_map: Mapping[str, Any],
    ) -> Optional[str]:
        """Resolve sprint_id across active/completed ledgers and warm headers."""
        rows_map = sprint_map.get("by_sprint_rows") or {}
        ledger_rows = list(rows_map.get(norm_sel) or ())
        if not ledger_rows:
            single = (sprint_map.get("by_sprint_id") or {}).get(norm_sel)
            if isinstance(single, Mapping):
                ledger_rows = [single]
        for row in ledger_rows:
            for cand in row.get("chat_ids") or ():
                try:
                    hit = cls._matchPoolId(str(cand).lower(), str(cand), cid_set)
                except ValueError:
                    hit = None
                if hit is not None:
                    return hit
        ranked = sorted(
            lead_headers,
            key=lambda h: (
                h.get("archetype") == "sprint",
                float(h.get("sort_epoch") or 0.0),
                float(h.get("json_mtime") or 0.0),
            ),
            reverse=True,
        )
        for hdr in ranked:
            if str(hdr.get("sprint_id") or "").strip().lower() == norm_sel:
                return str(hdr["chat_id"]).lower()
        return None

    @classmethod
    def resolveChat(
        cls,
        paths: Any,
        selector: str = "latest",
        account: Optional[str] = None,
        headers: Optional[Sequence[Mapping[str, Any]]] = None,
        sprint_map: Optional[Mapping[str, Any]] = None,
        allow_latest: bool = True,
    ) -> Tuple[str, str]:
        """Resolve one selector to (account, chat_id) across local stores."""
        raw_text = str("latest" if selector is None else selector).strip()
        norm_sel = cls.normSelector(raw_text)
        raw_hdrs = headers
        if raw_hdrs is None:
            accounts = cls.discoverAccounts(paths, account=account)
            if not accounts:
                raise ValueError(
                    "No QS accounts discovered under qs/data/ (no archived chats)."
                )
            raw_hdrs = HeaderCache.loadHeaders(
                paths, accounts, dedup_cross_account=False
            )
        leads, by_grp = cls.groupHeaders(raw_hdrs)
        if not leads:
            raise ValueError("No archived chats found in catalog.")
        if allow_latest and norm_sel in ("", "latest", "last"):
            top_cid = str(leads[0]["chat_id"]).lower()
            return str(by_grp[top_cid][0]["account"]), top_cid
        if not norm_sel:
            raise ValueError(
                f"Unknown archived chat selector: {raw_text} (not found)"
            )
        cid_set = set(by_grp.keys())
        hit = cls._matchPoolId(norm_sel, norm_sel, cid_set)
        if hit is None:
            eff_sprints = sprint_map if sprint_map is not None else cls.loadSprintMap(paths)
            hit = cls._matchSprintId(norm_sel, leads, cid_set, eff_sprints)
        if hit is None:
            raise ValueError(
                f"Unknown archived chat selector: {norm_sel} (not found)"
            )
        return str(by_grp[hit][0]["account"]), hit

    @classmethod
    def resolveIds(
        cls,
        paths: Any,
        selectors: Optional[Sequence[Any]],
        account: Optional[str] = None,
        headers: Optional[Sequence[Mapping[str, Any]]] = None,
        sprint_map: Optional[Mapping[str, Any]] = None,
        allow_latest: bool = True,
        strict: bool = True,
    ) -> List[str]:
        """Resolve a list of selectors into unique canonical chat_ids."""
        tokens = cls.parseSelectors(selectors)
        if not tokens:
            return []
        raw_hdrs = headers
        if raw_hdrs is None:
            accounts = cls.discoverAccounts(paths, account=account)
            if not accounts:
                if strict:
                    raise ValueError(
                        "No QS accounts discovered under qs/data/ (no archived chats)."
                    )
                return []
            raw_hdrs = HeaderCache.loadHeaders(
                paths, accounts, dedup_cross_account=False
            )
        leads, by_grp = cls.groupHeaders(raw_hdrs)
        if not leads:
            if strict:
                raise ValueError("No archived chats found in catalog.")
            return []
        cid_set = set(by_grp.keys())
        eff_sprints = sprint_map
        resolved: List[str] = []
        for tok in tokens:
            if allow_latest and tok in ("latest", "last"):
                hit: Optional[str] = str(leads[0]["chat_id"]).lower()
            elif not allow_latest and tok in ("latest", "last"):
                hit = None
            else:
                hit = cls._matchPoolId(tok, tok, cid_set)
                if hit is None:
                    if eff_sprints is None:
                        eff_sprints = cls.loadSprintMap(paths)
                    hit = cls._matchSprintId(tok, leads, cid_set, eff_sprints)
            if hit is None:
                if strict:
                    raise ValueError(
                        f"Unknown archived chat selector: {tok} (not found)"
                    )
                continue
            if hit not in resolved:
                resolved.append(hit)
        return resolved

    # Legacy snake_case 1-line compatibility aliases.
    discover_accounts = discoverAccounts
    norm_selector = normSelector
    extract_scope_id = extractScopeId
    parse_selectors = parseSelectors
    header_rank_key = headerRankKey
    group_headers = groupHeaders
    load_sprint_map = loadSprintMap
    resolve_chat = resolveChat
    resolve_ids = resolveIds
