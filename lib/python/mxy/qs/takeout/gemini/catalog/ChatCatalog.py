"""Multi-account Gemini chat discovery, listing, and digest resolution."""

import json
from pathlib import Path
import re
import time
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .ArchetypeClassifier import ArchetypeClassifier
from .ChatSearcher import ChatSearcher
from .ChatSelector import ChatSelector
from .HeaderCache import HeaderCache
from .RawHeaderExtractor import RawHeaderExtractor
from mxy import qs  # ProviderSpec
from mxy.core import log, workspace  # AtomicFileWriter, ProgressColumn, TextTable
from mxy.qs.takeout.gemini import digest, model, store  # DigestBundler, Chat, Turn, IntermediaryStore


class ChatCatalog:
    """Discovers, filters, formats, and bundles chats across local accounts."""

    NOT_YET_BUNDLED = "(not yet bundled)"
    MODE_PROSE = "prose"
    VALID_SOURCES = (
        "all",
        model.Turn.CAPTURE_GEMX_HARVEST,
        model.Turn.CAPTURE_GEMX_LIVE,
        model.Turn.CAPTURE_TAKEOUT,
    )
    VALID_PROVIDERS = qs.ProviderSpec.VALID_FILTERS
    RESERVED_INTER_DIRS = frozenset({"chats", "days", "events", "chat_mirrors"})
    _CHAT_SCOPE_RE = re.compile(
        r"(?:(?:https?://)?gemini\.google\.com/(?:u/\d+/)?app/|(?:^|/)(?:u/\d+/)?app/|@chat:)([A-Za-z0-9_-]{8,64})"
    )

    @classmethod
    def discoverAccounts(cls, paths: Any, account: Optional[str] = None) -> List[str]:
        """Discover sorted account slugs across Takeout, Tier-2, and mirrors."""
        return ChatSelector.discoverAccounts(
            paths, account=account, reserved_dirs=cls.RESERVED_INTER_DIRS
        )

    @classmethod
    def normSelector(cls, raw_selector: str) -> str:
        """Normalize a CLI selector by stripping @chat:, URLs, and #Turn anchors."""
        return ChatSelector.normSelector(raw_selector)

    @classmethod
    def resolveChat(
        cls,
        paths: Any,
        selector: str = "latest",
        account: Optional[str] = None,
        allow_latest: bool = True,
    ) -> Tuple[str, str]:
        """Resolve latest, exact, prefix, >=6-hex suffix, or sprint_id."""
        return ChatSelector.resolveChat(
            paths, selector=selector, account=account, allow_latest=allow_latest
        )

    @classmethod
    def canonicalDigestRel(cls, paths: Any, chat_id: str) -> Optional[str]:
        """Return workspace-relative canonical digest path if present."""
        b_dir = paths.bundles_dir()
        single = b_dir / f"chat_{chat_id}_digest.md"
        if single.is_file():
            return paths.format_rel(single)
        parts = sorted(b_dir.glob(f"chat_{chat_id}_digest_part*_of_*.md")) if b_dir.is_dir() else []
        return paths.format_rel(parts[0]) if parts else None

    @classmethod
    def _buildRecord(
        cls, paths: Any, account: str, chat: Any, inter_mt: float, mirror_mt: float
    ) -> Dict[str, Any]:
        """Construct a sortable metadata dictionary for one hydrated Chat."""
        hdr = HeaderCache.buildHeaderChat(paths, account, chat, inter_mt, mirror_mt)
        return {k: v for k, v in hdr.items() if not k.startswith("_")} | {"chat": chat}

    @classmethod
    def _loadAccountMap(cls, paths: Any, account: str) -> Dict[str, Tuple[Any, float, float]]:
        """Load merged Chat tuples for one account across Tier-2 and mirrors."""
        by_id: Dict[str, Tuple[Any, float, float]] = {}
        inter = store.IntermediaryStore(paths, account)
        if inter.chatsDir().is_dir():
            for chat in inter.iterChats():
                c_path = inter.chatPath(chat.chat_id)
                chat.account = account
                by_id[chat.chat_id] = (chat, c_path.stat().st_mtime if c_path.is_file() else 0.0, 0.0)
        m_root = paths.chat_mirrors_dir(account)
        if m_root.is_dir():
            for child in sorted(m_root.iterdir(), key=lambda p: p.name):
                c_json = child / "chat.json"
                if not (child.is_dir() and c_json.is_file()):
                    continue
                m_chat = model.Chat.fromDict(json.loads(c_json.read_text(encoding="utf-8")))
                m_chat.account = account
                m_mt = c_json.stat().st_mtime
                if m_chat.chat_id in by_id:
                    m_chat.mergeChat(by_id[m_chat.chat_id][0])
                    by_id[m_chat.chat_id] = (m_chat, by_id[m_chat.chat_id][1], m_mt)
                else:
                    by_id[m_chat.chat_id] = (m_chat, 0.0, m_mt)
        return by_id

    @classmethod
    def _loadRecords(
        cls, paths: Any, accounts: Sequence[str], dedup_cross_account: bool = False
    ) -> List[Dict[str, Any]]:
        """Load unified Chat records across Tier-2 and mirror stores."""
        records: List[Dict[str, Any]] = []
        for acct in accounts:
            by_id = cls._loadAccountMap(paths, acct)
            records.extend(cls._buildRecord(paths, acct, c, i_m, m_m) for c, i_m, m_m in by_id.values())
        if not dedup_cross_account:
            return records
        grouped: Dict[str, List[Dict[str, Any]]] = {}
        for rec in records:
            grouped.setdefault(rec["chat_id"], []).append(rec)
        merged: List[Dict[str, Any]] = []
        for grp in grouped.values():
            if len(grp) == 1:
                merged.append(grp[0])
                continue
            grp.sort(
                key=lambda r: (
                    not (r["account"] in ("default", "") or r["account"].startswith(("u_", "gaia_"))),
                    r["sort_epoch"],
                    r["turn_count"],
                ),
                reverse=True,
            )
            comb = model.Chat.fromDict(grp[0]["chat"].toDict())
            comb.account = grp[0]["account"]
            for other in grp[1 : ]:
                comb.mergeChat(other["chat"])
            max_mt = max(r["json_mtime"] for r in grp)
            merged.append(cls._buildRecord(paths, comb.account, comb, max_mt, max_mt))
        return merged

    @classmethod
    def listChats(
        cls,
        paths: Any,
        account: Optional[str] = None,
        source: str = "all",
        recent_hours: Optional[float] = None,
        query_regex: Optional[str] = None,
        limit: Optional[int] = 25,
        now_epoch: Optional[float] = None,
        title_regex: Optional[str] = None,
        archetype: Optional[str] = None,
        sprints_only: bool = False,
        provider: Optional[str] = None,
    ) -> Dict[str, Any]:
        """List and filter archived chats newest-first across accounts."""
        clean_src = str(source or "all").strip().lower()
        if clean_src not in cls.VALID_SOURCES:
            raise ValueError(f"Unknown source {source!r}; expected one of {cls.VALID_SOURCES}.")
        clean_prov = qs.ProviderSpec.normFilter(provider)
        clean_arch = str(archetype).strip().lower() if (archetype and str(archetype).strip()) else None
        if clean_arch is not None and clean_arch not in ArchetypeClassifier.VALID_ARCHETYPES:
            raise ValueError(f"Unknown archetype {archetype!r}; expected {ArchetypeClassifier.VALID_ARCHETYPES}.")
        rx = re.compile(query_regex, re.IGNORECASE) if query_regex else None
        title_rx = re.compile(title_regex, re.IGNORECASE) if title_regex else None
        now_val = float(now_epoch) if now_epoch is not None else time.time()
        cutoff = (now_val - float(recent_hours) * 3600.0) if recent_hours is not None else None
        accounts = cls.discoverAccounts(paths, account=account)
        sprint_idx = cls.loadSprintIndex(paths) if (sprints_only or rx is not None) else None
        matched: List[Dict[str, Any]] = []
        for hdr in HeaderCache.loadHeaders(paths, accounts):
            hdr_prov = qs.ProviderSpec.normalize(hdr.get("provider"))
            if clean_prov != qs.ProviderSpec.FILTER_ALL and hdr_prov != clean_prov:
                continue
            if clean_src != "all" and hdr["capture_source"] != clean_src:
                continue
            if cutoff is not None and hdr["sort_epoch"] < cutoff:
                continue
            if title_rx is not None and not title_rx.search(str(hdr.get("title") or "")):
                continue
            hdr_out = cls._filterArchSprint(paths, hdr, clean_arch, sprints_only, sprint_idx)
            if hdr_out is None:
                continue
            hdr_out["provider"] = hdr_prov
            if rx is not None and not cls._matchesQueryRegex(paths, hdr_out, rx):
                continue
            matched.append(hdr_out)
        matched.sort(
            key=lambda r: (r["sort_epoch"], r["json_mtime"], r["last_turn_at"], r["chat_id"]),
            reverse=True,
        )
        sliced = matched[ : int(limit)] if (limit is not None and int(limit) > 0) else matched
        return {
            "accounts": accounts,
            "provider": clean_prov,
            "total_matched": len(matched),
            "count": len(sliced),
            "chats": sliced,
        }

    @classmethod
    def _extractScopeChatId(cls, raw_val: Any) -> Optional[str]:
        """Extract normalized chat_id from URL, @chat: shorthand, or token."""
        return ChatSelector.extractScopeId(raw_val)

    @classmethod
    def loadSprintIndex(cls, paths: Any) -> Dict[str, Dict[str, Any]]:
        """Read tasks/data/sprints/*.json read-only into sprint/chat maps."""
        by_sprint: Dict[str, Dict[str, Any]] = {}
        by_chat: Dict[str, Dict[str, Any]] = {}
        sprints_dir = paths.projects_root / "tasks" / "data" / "sprints"
        if not sprints_dir.is_dir():
            return {"by_sprint_id": by_sprint, "by_chat_id": by_chat}
        for p in sorted(sprints_dir.glob("*.json"), key=lambda item: item.name):
            if not p.is_file():
                continue
            try:
                raw = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError, TypeError):
                continue
            if not isinstance(raw, Mapping):
                continue
            sid = str(raw.get("sprint_id") or p.stem).strip()
            batches = raw.get("batches")
            has_b = isinstance(batches, Sequence) and not isinstance(batches, (str, bytes))
            entry: Dict[str, Any] = {
                "sprint_id": sid,
                "title": str(raw.get("title") or "").strip(),
                "status": str(raw.get("status") or raw.get("state") or "UNKNOWN").strip().upper(),
                "ledger_rel": f"tasks/data/sprints/{p.name}",
                "planned_batches": len(batches) if has_b else 0,
                "chat_ids": [],
            }
            cands: List[Any] = [
                raw.get("chat_id"), raw.get("sprint_chat_id"),
                raw.get("worker_chat_id"), raw.get("chat_scope"),
            ]
            if has_b:
                for b_item in batches:
                    if isinstance(b_item, Mapping):
                        cands.extend((b_item.get("chat_id"), b_item.get("chat_scope")))
            for cand in cands:
                cid = cls._extractScopeChatId(cand)
                if cid and cid not in entry["chat_ids"]:
                    entry["chat_ids"].append(cid)
                    by_chat[cid] = entry
            by_sprint[sid.lower()] = entry
            by_sprint[p.stem.lower()] = entry
        return {"by_sprint_id": by_sprint, "by_chat_id": by_chat}

    @classmethod
    def _filterArchSprint(
        cls,
        paths: Any,
        hdr: Mapping[str, Any],
        clean_arch: Optional[str],
        sprints_only: bool,
        sprint_idx: Optional[Mapping[str, Dict[str, Any]]],
    ) -> Optional[Dict[str, Any]]:
        """Evaluate cached archetype and optional sprint ledger filters."""
        out = dict(hdr)
        hdr_arch = out.get("archetype")
        if (clean_arch or sprints_only) and hdr_arch not in ArchetypeClassifier.VALID_ARCHETYPES:
            chat = HeaderCache.hydrateChat(paths, str(out["account"]), str(out["chat_id"]))
            if chat is not None:
                hdr_arch = ArchetypeClassifier.classifyArchetype(chat)
                out["archetype"] = hdr_arch
                if not out.get("sprint_id"):
                    out["sprint_id"] = RawHeaderExtractor.inferSprintId(chat)
        if clean_arch is not None and hdr_arch != clean_arch:
            return None
        cid_low = str(out.get("chat_id") or "").lower()
        sid_raw = str(out.get("sprint_id") or "").strip()
        by_chat = (sprint_idx or {}).get("by_chat_id") or {}
        by_sprint = (sprint_idx or {}).get("by_sprint_id") or {}
        ledger = by_chat.get(cid_low) or (by_sprint.get(sid_raw.lower()) if sid_raw else None)
        if not sprints_only:
            if ledger is not None and not sid_raw:
                out["sprint_id"] = ledger["sprint_id"]
            return out
        if hdr_arch != ArchetypeClassifier.ARCHETYPE_SPRINT and not sid_raw and ledger is None:
            return None
        out["sprint_id"] = ledger["sprint_id"] if ledger is not None else (sid_raw or None)
        out["sprint_status"] = ledger["status"] if ledger is not None else "UNTRACKED"
        out["sprint_ledger_path"] = ledger["ledger_rel"] if ledger is not None else None
        out["planned_batches"] = ledger["planned_batches"] if ledger is not None else None
        return out

    @classmethod
    def _matchesQueryRegex(cls, paths: Any, hdr: Mapping[str, Any], rx: re.Pattern[str]) -> bool:
        """Match warm header fields or non-hydrated turn files for list -g."""
        return ChatSearcher.matchesChat(paths, hdr, rx)

    @staticmethod
    def _formatWideTable(
        rows: Sequence[Mapping[str, Any]],
        total: int,
        legend: str,
        prov_filter: str,
        show_prov_ctx: bool,
        max_title_chars: int,
    ) -> str:
        """Render wide multi-column table output via mxy.core.log.TextTable."""
        prov_note = f" | provider: {prov_filter}" if show_prov_ctx else ""
        banner = f"=== QS Gemini Chats (showing {len(rows)} of {total} | accounts: {legend}{prov_note}) ==="
        if not rows:
            return f"{banner}\n(no matching chats)"
        norm_rows = [{**r, "provider": qs.ProviderSpec.normalize(r.get("provider"))} for r in rows]
        specs = [
            ("CHAT_ID", "chat_id", "left"), ("SHORTHAND", "shorthand", "left"),
            ("PROV", "provider", "left"), ("ACCOUNT", "account", "left"),
            ("SOURCE", "capture_source", "left"), ("TURNS", "turn_count", "right"),
            ("DATE", "date_ymd", "left"), ("DIGEST", "digest_path", "left"),
        ]
        cols = [
            log.ProgressColumn(
                k, label=lbl, align=al,
                width=max(len(lbl), *(len(str(r.get(k) or "")) for r in norm_rows)),
            )
            for lbl, k, al in specs
        ]
        w_cap = max(int(max_title_chars), 96)
        t_w = min(w_cap, max(24, *(len(str(r.get("title") or "")) for r in norm_rows)))
        cols.append(log.ProgressColumn("title", label="TITLE", width=t_w, align="left"))
        tbl = log.TextTable(cols, title=banner, sep="  ")
        return "\n".join(ln.rstrip() for ln in tbl.renderLines(norm_rows))

    @classmethod
    def formatListTable(
        cls,
        list_result: Mapping[str, Any],
        max_title_chars: int = 50,
        wide: bool = False,
        full_id: bool = False,
    ) -> str:
        """Render a <=80-col compact table via TextTable, or wide/full_id."""
        spec = qs.ProviderSpec
        rows = list(list_result.get("chats") or ())
        acct_pool = sorted({*(list_result.get("accounts") or ()), *(r.get("account") or "" for r in rows)} - {""})
        codes = HeaderCache.assignAccountCodes(acct_pool)
        legend = ", ".join(f"{codes[a]}={a}" for a in acct_pool) if acct_pool else "none"
        total = int(list_result.get("total_matched") or 0)
        prov_filter = spec.normFilter(list_result.get("provider"))
        row_provs = sorted({spec.normalize(r.get("provider")) for r in rows})
        show_prov = prov_filter != spec.FILTER_ALL or any(p != spec.DEFAULT_PROVIDER for p in row_provs)
        if wide:
            return cls._formatWideTable(rows, total, legend, prov_filter, show_prov, max_title_chars)
        prov_tag = (
            f" | prov={prov_filter}"
            if prov_filter != spec.FILTER_ALL
            else (f" | provs={','.join(row_provs)}" if show_prov else "")
        )
        banner = f"QS Chats {len(rows)}/{total}{prov_tag} | {legend} | H/L/T *=doc"
        if not full_id and len(banner) > 80:
            banner = banner[ : 79].rstrip() + "$"
        if not rows:
            return f"{banner}\n(no matching chats)"
        id_w = max(8, *(len(str(r.get("chat_id") or "")) for r in rows)) if full_id else 8
        t_cap = max(8, int(max_title_chars)) if full_id else min(max(8, int(max_title_chars)), 52)
        cols = [
            log.ProgressColumn("date", label="DATE", width=10, align="left"),
            log.ProgressColumn("trn", label="TRN", width=3, align="right"),
            log.ProgressColumn("flags", label="AS*", width=3, align="left"),
            log.ProgressColumn("cid", label=("CHAT_ID" if full_id else "ID8"), width=id_w, align="left"),
            log.ProgressColumn("title", label="TITLE", width=t_cap, align="left"),
        ]
        table_rows: List[Dict[str, Any]] = []
        for r in rows:
            trn_n = int(r.get("turn_count") or 0)
            a_ch = codes.get(str(r.get("account") or ""), "?")
            s_ch = r.get("source_code") or HeaderCache.sourceFlag(str(r.get("capture_source") or ""))
            art = "*" if (r.get("has_artifact") or r.get("is_bundled") or r.get("has_transcript")) else " "
            cid = str(r.get("chat_id") or "")
            r_prov = spec.normalize(r.get("provider"))
            raw_t = str(r.get("title") or "")
            if r_prov != spec.DEFAULT_PROVIDER:
                raw_t = f"({spec.shortCode(r_prov)}) {raw_t}"
            table_rows.append({
                "date": str(r.get("date_ymd") or "0000-00-00")[ : 10],
                "trn": str(trn_n) if (full_id or trn_n < 1000) else "999",
                "flags": f"{a_ch}{s_ch}{art}",
                "cid": cid if full_id else cid[ : 8],
                "title": raw_t,
            })
        tbl = log.TextTable(cols, title=banner, sep=" ", max_width=(None if full_id else 80))
        return "\n".join(ln.rstrip() for ln in tbl.renderLines(table_rows))

    @classmethod
    def _loadTargetedRecords(
        cls,
        paths: Any,
        accounts: Sequence[str],
        target_ids: Sequence[str],
        dedup_cross_account: bool = False,
    ) -> List[Dict[str, Any]]:
        """Hydrate only resolved target_ids across accounts via HeaderCache."""
        wanted = {str(cid).lower() for cid in target_ids if cid}
        raw_hdrs = [
            h for h in HeaderCache.loadHeaders(paths, accounts, dedup_cross_account=False)
            if str(h.get("chat_id") or "").lower() in wanted
        ]
        if not dedup_cross_account:
            out: List[Dict[str, Any]] = []
            for h in raw_hdrs:
                chat = HeaderCache.hydrateChat(paths, str(h["account"]), str(h["chat_id"]))
                if chat is not None:
                    chat.account = str(h["account"])
                    mt = float(h.get("json_mtime") or 0.0)
                    out.append(cls._buildRecord(paths, chat.account, chat, mt, mt))
            return out
        _, by_grp = ChatSelector.groupHeaders(raw_hdrs)
        merged: List[Dict[str, Any]] = []
        for cid in (str(c).lower() for c in target_ids):
            grp = by_grp.get(cid) or []
            lead = HeaderCache.hydrateChat(paths, str(grp[0]["account"]), cid) if grp else None
            if lead is None:
                continue
            lead.account = str(grp[0]["account"])
            for other_h in grp[1 : ]:
                other = HeaderCache.hydrateChat(paths, str(other_h["account"]), cid)
                if other is not None:
                    lead.mergeChat(other)
            max_mt = max(float(h.get("json_mtime") or 0.0) for h in grp)
            merged.append(cls._buildRecord(paths, lead.account, lead, max_mt, max_mt))
        return merged

    @classmethod
    def _selectBundleTargets(
        cls,
        paths: Any,
        is_digest: bool,
        account: Optional[str],
        chat_ids: Optional[Sequence[str]],
        f_kw: Mapping[str, Any],
        limit_chats: Optional[int],
        reverse: bool,
        provider: Optional[str] = None,
    ) -> Tuple[List[Tuple[Any, List[Any]]], List[str], List[str]]:
        """Validate account/provider scope and resolve bundle selectors."""
        bundler = digest.DigestBundler
        clean_prov = qs.ProviderSpec.normFilter(provider)
        raw_sels = ChatSelector.parseSelectors(chat_ids)
        q_rx = f_kw.get("query_regex")
        if is_digest and not raw_sels and not q_rx and not f_kw.get("start_ymd") and not f_kw.get("end_ymd"):
            raise ValueError("Pass a CHAT_ID (or 'latest'), -c CHAT_ID, or -g REGEX to digest.")
        accounts = cls.discoverAccounts(paths, account=account)
        if not accounts:
            raise ValueError(
                f"No accounts found under qs/data/account/ or qs/data/{paths.TIER2_DIR}/; pass --account ACCOUNT."
            )
        if account is None and not is_digest and not raw_sels and not q_rx and len(accounts) > 1:
            raise ValueError(f"Multiple accounts discovered ({', '.join(accounts)}); pass --account ACCOUNT.")
        has_latest = any(s in ("latest", "last") for s in raw_sels)
        exp_map: Dict[str, str] = {}
        for s in (tok for tok in raw_sels if tok not in ("latest", "last")):
            hits = ChatSelector.resolveIds(paths, [s], account=account, allow_latest=False, strict=is_digest)
            if hits:
                exp_map[s] = hits[0]
        if raw_sels and not has_latest:
            t_ids = list(dict.fromkeys(exp_map[s] for s in raw_sels if s in exp_map))
            records = cls._loadTargetedRecords(paths, accounts, t_ids, dedup_cross_account=(account is None))
            selectors = [exp_map.get(s, s) for s in raw_sels]
        else:
            records = cls._loadRecords(paths, accounts, dedup_cross_account=(account is None))
            selectors = ["latest" if s in ("latest", "last") else exp_map.get(s, s) for s in raw_sels]
        if clean_prov != qs.ProviderSpec.FILTER_ALL:
            records = [r for r in records if r["chat"].provider == clean_prov]
        if "latest" in selectors:
            by_key = {(r["account"], r["chat_id"]): r for r in records}
            pool = bundler.selectChats([r["chat"] for r in records], **f_kw)
            if not pool:
                raise ValueError("No matching chats found to resolve 'latest'.")
            newest, _ = max(
                pool,
                key=lambda p: (
                    by_key[(p[0].account, p[0].chat_id)]["sort_epoch"],
                    by_key[(p[0].account, p[0].chat_id)]["json_mtime"],
                    p[0].chat_id,
                ),
            )
            selectors = [newest.chat_id if s == "latest" else s for s in selectors]
        selected = bundler.selectChats(
            [r["chat"] for r in records], chat_ids=selectors or None, limit_chats=limit_chats, reverse=reverse, **f_kw
        )
        if is_digest and not selected:
            raise ValueError(f"No matching chats found for selector: {', '.join(raw_sels) or q_rx}")
        return selected, selectors, accounts

    @classmethod
    def _resolveTargetPaths(
        cls,
        paths: Any,
        is_digest: bool,
        selected: Sequence[Tuple[Any, List[Any]]],
        output_dir_or_file: Optional[str | Path],
        meta: Mapping[str, Any],
        scope_slug: str,
        total_parts: int,
    ) -> List[Path]:
        """Compute atomic output file path(s) for digests or bundles."""
        bundler = digest.DigestBundler
        raw_out = (
            Path(output_dir_or_file).expanduser().resolve()
            if output_dir_or_file is not None
            else paths.bundles_dir().resolve()
        )
        if output_dir_or_file is not None and raw_out.suffix.lower() in (".md", ".txt"):
            return [
                raw_out if total_parts == 1 else raw_out.parent / f"{raw_out.stem}_part{i :02d}_of_{total_parts :02d}{raw_out.suffix}"
                for i in range(1, total_parts + 1)
            ]
        if is_digest and len(selected) == 1:
            stem = f"chat_{selected[0][0].chat_id}_digest"
            return [
                raw_out / (f"{stem}.md" if total_parts == 1 else f"{stem}_part{i :02d}_of_{total_parts :02d}.md")
                for i in range(1, total_parts + 1)
            ]
        return [
            raw_out / bundler.defaultFilename(meta["mode"], scope_slug, meta["start_ymd"], meta["end_ymd"], i, total_parts)
            for i in range(1, total_parts + 1)
        ]

    @staticmethod
    def _buildBundleReports(
        paths: Any,
        selected: Sequence[Tuple[Any, List[Any]]],
        targets: Sequence[Path],
        parts: Sequence[str],
        all_rels: Sequence[str],
        total_tok: int,
        mode: str,
        collapse_probes: bool,
        include_thoughts: bool,
    ) -> List[Dict[str, Any]]:
        """Assemble per-chat token and output-path summaries for bundleChats."""
        bundler = digest.DigestBundler
        tick = "\x60"
        reports: List[Dict[str, Any]] = []
        for idx, (chat, turns) in enumerate(selected, start=1):
            sec = bundler.renderChatSection(
                chat, turns, idx, len(selected), mode, collapse_probes, include_thoughts
            )
            marker = f"**Chat ID:** {tick}{chat.chat_id}{tick}"
            c_rels = [paths.format_rel(p) for p, txt in zip(targets, parts) if marker in txt]
            est_tok = total_tok if len(selected) == 1 else bundler.estimateTokens(sec)
            clean_t = re.sub(r"\s+", " ", str(chat.title() or "").strip()) or "(untitled)"
            reports.append(
                {
                    "chat_id": chat.chat_id,
                    "provider": chat.provider,
                    "shorthand": f"@chat:{chat.chat_id}",
                    "account": chat.account,
                    "turns_shown": len(turns),
                    "turns_total": len(chat.turns),
                    "estimated_tokens": est_tok,
                    "title": clean_t,
                    "output_rel_paths": c_rels or list(all_rels),
                }
            )
        return reports

    @classmethod
    def bundleChats(
        cls, paths: Any, is_digest: bool = False, account: Optional[str] = None,
        output_dir_or_file: Optional[str | Path] = None, mode: str = MODE_PROSE,
        chat_ids: Optional[Sequence[str]] = None, start_ymd: Optional[str] = None,
        end_ymd: Optional[str] = None, query_regex: Optional[str] = None,
        min_turns: int = 1, exclude_auto_sprint: bool = False,
        limit_chats: Optional[int] = None, reverse: bool = False,
        collapse_probe_results: bool = True, max_pack_kb: Optional[int] = None,
        include_thoughts: bool = False, turns_spec: Optional[str] = None,
        max_tokens: Optional[int] = -1, provider: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Resolve chats across accounts/providers and write digest/bundle(s)."""
        bundler = digest.DigestBundler
        eff_max = bundler.DEFAULT_MAX_TOKENS if max_tokens == -1 else max_tokens
        f_kw = {
            "start_ymd": start_ymd, "end_ymd": end_ymd, "query_regex": query_regex,
            "min_turns": min_turns, "exclude_auto_sprint": exclude_auto_sprint, "turns_spec": turns_spec,
        }
        selected, selectors, accounts = cls._selectBundleTargets(
            paths, is_digest, account, chat_ids, f_kw, limit_chats, reverse, provider=provider
        )
        matched_accts = sorted({c.account for c, _ in selected if c.account})
        acct_lbl = matched_accts[0] if len(matched_accts) == 1 else (", ".join(matched_accts) or accounts[0])
        scope_slug = (
            selected[0][0].chat_id
            if (len(selected) == 1 and (is_digest or selectors))
            else (query_regex if query_regex else ("_".join(selectors[ : 2]) if selectors else "all"))
        )
        parts, meta = bundler.renderDigestParts(
            selected, account=acct_lbl, mode=mode, collapse_probe_results=collapse_probe_results,
            scope_label=scope_slug, max_pack_kb=max_pack_kb, include_thoughts=include_thoughts, max_tokens=eff_max,
        )
        targets = cls._resolveTargetPaths(paths, is_digest, selected, output_dir_or_file, meta, scope_slug, len(parts))
        for target, content in zip(targets, parts):
            workspace.AtomicFileWriter.write_text_atomic(target, content)
        all_rels, total_tok = [paths.format_rel(p) for p in targets], sum(meta["part_token_estimates"])
        reports = cls._buildBundleReports(
            paths, selected, targets, parts, all_rels, total_tok,
            meta["mode"], collapse_probe_results, include_thoughts,
        )
        return {
            **meta, "provider": qs.ProviderSpec.normFilter(provider),
            "output_paths": targets, "output_rel_paths": all_rels,
            "total_token_estimate": total_tok, "matched_chats": reports,
        }

    @classmethod
    def formatBundleReport(cls, meta: Mapping[str, Any], is_digest: bool = False) -> str:
        """Format concise stdout summary and per-chat breakdown for bundles."""
        tag = "[DIGEST]" if is_digest else "[BUNDLE]"
        out_rels = list(meta.get("output_rel_paths") or ())
        est = int(meta.get("total_token_estimate") or 0)
        lines = [
            f"{tag} Mode={meta['mode']} | Thoughts={meta['include_thoughts']} | "
            f"Chats={meta['chat_count']} | Turns={meta['turn_count']} | "
            f"EstTokens=~{est :,} | Wrote {len(out_rels)} file(s): {', '.join(out_rels)}"
        ]
        for it in meta.get("matched_chats") or ():
            it_tok = int(it["estimated_tokens"])
            lines.append(
                f"  - {it['chat_id']} ({it['shorthand']}) | account={it['account']} | "
                f"turns={it['turns_shown']}/{it['turns_total']} | ~{it_tok :,} tok | "
                f"{it['title']} -> {', '.join(it['output_rel_paths'])}"
            )
        return "\n".join(lines)

    # Legacy snake_case 1-line compatibility aliases.
    discover_accounts = discoverAccounts
    normalize_chat_selector = normSelector
    norm_selector = normSelector
    resolve_chat = resolveChat
    resolve_canonical_digest_rel = canonicalDigestRel
    canonical_digest_rel = canonicalDigestRel
    list_chats = listChats
    load_sprint_ledger_index = loadSprintIndex
    load_sprint_index = loadSprintIndex
    format_list_table = formatListTable
    bundle_chats = bundleChats
    format_bundle_report = formatBundleReport
    _build_record = _buildRecord
    _load_records = _loadRecords
    _extract_scope_chat_id = _extractScopeChatId
    _filter_archetype_and_sprint = _filterArchSprint
    _matches_query_regex = _matchesQueryRegex
    _select_bundle_targets = _selectBundleTargets
    _resolve_target_paths = _resolveTargetPaths
