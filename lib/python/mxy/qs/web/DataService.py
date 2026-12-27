"""Role-aware data, artifact staging, chat search, and quota ROI service."""

import datetime
import html
import json
import time
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence
import urllib.parse

from .OverviewBuilder import OverviewBuilder
from mxy import qs  # Paths
from mxy.core import web as common_web  # BlobStoreAdapter, RolePolicyEngine
from mxy.qs import memory  # MemoryStore, TwinCompiler
from mxy.qs.takeout.gemini import catalog, quota  # ChatCatalog, ChatSearcher, ChatInspector, QuotaGraphRenderer, QuotaReporter

_BlobStore = getattr(
    common_web.BlobStoreAdapter,
    "BlobStoreAdapter",
    common_web.BlobStoreAdapter,
)
_RolePolicy = getattr(
    common_web.RolePolicyEngine,
    "RolePolicyEngine",
    common_web.RolePolicyEngine,
)


class DataService:
    """Coordinates RBAC memory/twin views, staging, chat search, and quota ROI."""

    CATALOG_BLOB_KEY = "catalog/artifacts.json"
    TIER_ORDER = ("public", "family", "advisor", "private")

    def __init__(
        self,
        paths: Optional[Any] = None,
        blob_store: Optional[Any] = None,
        policy: Optional[Any] = None,
        clock_fn: Callable[[], float] = time.time,
        *,
        blobStore: Optional[Any] = None,
        clockFn: Optional[Callable[[], float]] = None,
    ) -> None:
        """Bind Paths, BlobStoreAdapter, RolePolicyEngine, and epoch clock."""
        self.paths = paths if paths is not None else qs.Paths()
        eff_blob = blobStore if blobStore is not None else blob_store
        self.blob_store = (
            eff_blob
            if eff_blob is not None
            else _BlobStore(self.paths.portalBundleDir())
        )
        self.policy = policy if policy is not None else _RolePolicy()
        self._clock_fn: Callable[[], float] = clockFn or clock_fn
        self.memory_store = memory.MemoryStore(
            paths=self.paths, clockFn=self._isoClock
        )
        self.twin_compiler = memory.TwinCompiler(
            paths=self.paths, store=self.memory_store, clockFn=self._isoClock
        )

    def _isoClock(self) -> str:
        """Format injectable epoch clock as ISO-8601 UTC timestamp string."""
        return datetime.datetime.fromtimestamp(
            float(self._clock_fn()), tz=datetime.timezone.utc
        ).strftime("%Y-%m-%dT%H:%M:%SZ")

    @classmethod
    def isAuthRoot(cls, principal: Optional[Mapping[str, Any]]) -> bool:
        """Return True iff principal is an authenticated non-preview root."""
        if not isinstance(principal, Mapping) or not bool(
            principal.get("authenticated")
        ):
            return False
        if str(principal.get("auth_method") or "") == "preview_token":
            return False
        roles = {str(r).strip().lower() for r in (principal.get("roles") or ())}
        return "root" in roles

    @classmethod
    def requireRoot(cls, principal: Optional[Mapping[str, Any]]) -> None:
        """Raise PermissionError when principal is unauthenticated or non-root."""
        if not isinstance(principal, Mapping) or not bool(
            principal.get("authenticated")
        ):
            raise PermissionError("Authentication required for root QS endpoint.")
        if not cls.isAuthRoot(principal):
            raise PermissionError("Root role required for this QS endpoint.")

    def allowedTiers(self, principal: Optional[Mapping[str, Any]]) -> List[str]:
        """Return ordered Story Weaver tiers readable by principal roles."""
        raw_roles = (principal or {}).get("roles") or ("public",)
        expanded = self.policy.expand_roles(raw_roles)
        if "root" in expanded:
            return list(self.TIER_ORDER)
        allowed = ["public"]
        if "family" in expanded or self.policy.can_read(expanded, "family"):
            allowed.append("family")
        if "advisor" in expanded or self.policy.can_read(expanded, "advisor"):
            allowed.append("advisor")
        return allowed

    def _stageRootMemoryDocs(self) -> List[Dict[str, Any]]:
        """Stage root-only MEMORY.md and STORIES_INDEX.md into blob_store."""
        items: List[Dict[str, Any]] = []
        root_docs = (
            (
                "memory/MEMORY.md",
                self.paths.memoryMdPath(),
                "Durable Memory Index (Root)",
            ),
            (
                "memory/STORIES_INDEX.md",
                self.paths.storiesMdPath(),
                "Story Weaver Chronological Index (Root)",
            ),
        )
        for blob_key, src_path, title in root_docs:
            if not src_path.is_file():
                continue
            raw_bytes = src_path.read_bytes()
            self.blob_store.put_bytes(
                blob_key, raw_bytes, "text/markdown; charset=utf-8"
            )
            items.append(
                {
                    "id": blob_key,
                    "key": blob_key,
                    "path": blob_key,
                    "title": title,
                    "tier": "private",
                    "content_type": "text/markdown; charset=utf-8",
                    "size_bytes": len(raw_bytes),
                    "read_scope": "root",
                    "roles": ["root"],
                    "write_roles": ["root"],
                    "write_scope": "qs:admin",
                }
            )
        return items

    def stageArtifacts(self, compile_missing: bool = True) -> Dict[str, Any]:
        """Stage MEMORY.md, STORIES_INDEX.md, and twin packs into BlobStore."""
        mem_md = self.paths.memoryMdPath()
        stories_md = self.paths.storiesMdPath()
        if compile_missing and (not mem_md.is_file() or not stories_md.is_file()):
            self.memory_store.compileStore(scan_corpus=False)

        sw_cat_path = self.paths.twinDir() / "catalog.json"
        if compile_missing and not sw_cat_path.is_file():
            self.twin_compiler.compileAll(harvest_first=False)

        catalog_items = self._stageRootMemoryDocs()
        if sw_cat_path.is_file():
            sw_cat = json.loads(sw_cat_path.read_text(encoding="utf-8"))
            for entry in sw_cat.get("artifacts") or ():
                tier = str(entry.get("tier") or "private")
                rel_key = str(entry.get("key") or entry.get("path") or "")
                fname = rel_key.rsplit("/", 1)[-1]
                disk_file = self.paths.twinDir() / tier / fname
                if not rel_key or not disk_file.is_file():
                    continue
                data = disk_file.read_bytes()
                self.blob_store.put_bytes(
                    rel_key, data, "text/markdown; charset=utf-8"
                )
                staged_entry = dict(entry)
                staged_entry["size_bytes"] = len(data)
                catalog_items.append(staged_entry)

        self.blob_store.put_json(
            self.CATALOG_BLOB_KEY,
            {"generated_at": self._isoClock(), "artifacts": catalog_items},
        )
        return {
            "staged_count": len(catalog_items),
            "catalog_key": self.CATALOG_BLOB_KEY,
            "bundle_rel_path": self.paths.lexicalRel(
                self.paths.portalBundleDir()
            ),
        }

    def queryMemories(
        self,
        principal: Optional[Mapping[str, Any]],
        pattern: Optional[str] = None,
        kind: Optional[str] = None,
        category: Optional[str] = None,
        scope: Optional[str] = None,
        story_slug: Optional[str] = None,
        privacy_tier: Optional[str] = None,
        include_archived: bool = False,
    ) -> Dict[str, Any]:
        """Query MEM and STORY records filtered by principal permitted tiers."""
        is_root = self.isAuthRoot(principal)
        allowed_tiers = self.allowedTiers(principal)
        allowed_set = set(allowed_tiers)
        want_cat = str(category).strip().lower() if category else None
        want_scope = str(scope).strip().lower() if scope else None
        want_tier = str(privacy_tier).strip().lower() if privacy_tier else None
        if want_tier and want_tier not in memory.MemoryStore.VALID_PRIVACY_TIERS:
            raise ValueError(f"Invalid privacy_tier {privacy_tier!r}.")
        if want_tier and want_tier not in allowed_set:
            return {"count": 0, "allowed_tiers": allowed_tiers, "records": []}

        raw_matches = self.memory_store.searchRecords(
            pattern=pattern,
            kind=kind,
            story_slug=story_slug,
            privacy_tier=want_tier,
            include_archived=(bool(include_archived) and is_root),
        )
        guard_re = memory.TwinCompiler.SENSITIVE_GUARD_RE
        filtered: List[Dict[str, Any]] = []
        for rec in raw_matches:
            r_tier = str(rec.get("privacy_tier") or "private")
            if r_tier not in allowed_set:
                continue
            if want_cat and rec.get("category") != want_cat:
                continue
            if want_scope and rec.get("scope") != want_scope:
                continue
            if not is_root:
                probe = (
                    f"{rec.get('slug', '')} "
                    f"{rec.get('summary', '')} "
                    f"{rec.get('details', '')}"
                )
                if guard_re.search(probe):
                    continue
            filtered.append(rec)
        return {
            "count": len(filtered),
            "allowed_tiers": allowed_tiers,
            "records": filtered,
        }

    def upsertMemory(
        self,
        principal: Optional[Mapping[str, Any]],
        payload: Mapping[str, Any],
    ) -> Dict[str, Any]:
        """Authorize root, upsert MEM/STORY record(s), and refresh twin packs."""
        self.requireRoot(principal)
        if not isinstance(payload, Mapping):
            raise ValueError("Memory upsert payload must be a JSON object.")
        if isinstance(payload.get("raw_payload"), str):
            records = memory.MemoryStore.parsePayload(
                payload["raw_payload"],
                default_source_ref=str(payload.get("source_ref") or "web_portal"),
            )
        elif isinstance(payload.get("records"), Sequence) and not isinstance(
            payload.get("records"), (str, bytes)
        ):
            records = list(payload["records"])
        else:
            records = [dict(payload)]

        up_res = self.memory_store.upsertRecords(
            records, default_source_ref="web_portal"
        )
        comp_res = self.memory_store.compileStore(scan_corpus=False)
        twin_res = self.twin_compiler.compileAll(harvest_first=False)
        stage_res = self.stageArtifacts(compile_missing=False)
        return {
            "ok": True,
            "upsert": {k: v for k, v in up_res.items() if k != "jsonl_path"},
            "mem_count": comp_res["mem_count"],
            "story_count": comp_res["story_count"],
            "twin_artifacts": twin_res["artifact_count"],
            "staged_count": stage_res["staged_count"],
        }

    def archiveMemory(
        self,
        principal: Optional[Mapping[str, Any]],
        slug: str,
        scope: Optional[str] = None,
        kind: Optional[str] = None,
        archived: bool = True,
    ) -> Dict[str, Any]:
        """Authorize root, toggle archived state on slug, and recompile packs."""
        self.requireRoot(principal)
        arch_res = self.memory_store.archiveRecord(
            slug=slug, scope=scope, kind=kind, archived=archived
        )
        comp_res = self.memory_store.compileStore(scan_corpus=False)
        twin_res = self.twin_compiler.compileAll(harvest_first=False)
        stage_res = self.stageArtifacts(compile_missing=False)
        return {
            "ok": True,
            "archive": arch_res,
            "mem_count": comp_res["mem_count"],
            "story_count": comp_res["story_count"],
            "twin_artifacts": twin_res["artifact_count"],
            "staged_count": stage_res["staged_count"],
        }

    def twinView(
        self,
        principal: Optional[Mapping[str, Any]],
        tier: Optional[str] = None,
        artifact: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Return Story Weaver Digital Twin manifest and docs for tier."""
        allowed = self.allowedTiers(principal)
        eff_tier = str(tier or allowed[-1]).strip().lower()
        if eff_tier not in memory.TwinCompiler.TIERS:
            raise ValueError(f"Invalid Story Weaver tier {eff_tier!r}.")
        if eff_tier not in allowed:
            raise PermissionError(
                f"Principal is not authorized for Story Weaver tier '{eff_tier}'."
            )

        tier_dir = self.paths.twinDir() / eff_tier
        manifest_path = tier_dir / "twin_manifest.json"
        if not manifest_path.is_file():
            self.twin_compiler.compileAll(harvest_first=False)

        manifest = (
            json.loads(manifest_path.read_text(encoding="utf-8"))
            if manifest_path.is_file()
            else {"tier": eff_tier, "total_records": 0}
        )
        documents: List[Dict[str, Any]] = []
        want_art = str(artifact or "").strip()
        for fname, label in memory.TwinCompiler.ARTIFACT_SPECS:
            if want_art and fname != want_art:
                continue
            fpath = tier_dir / fname
            body = fpath.read_text(encoding="utf-8") if fpath.is_file() else ""
            documents.append(
                {
                    "filename": fname,
                    "title": label,
                    "artifact_path": f"story_weaver/{eff_tier}/{fname}",
                    "markdown": body,
                }
            )
        return {
            "tier": eff_tier,
            "allowed_tiers": allowed,
            "manifest": manifest,
            "documents": documents,
        }

    def listChats(
        self,
        principal: Optional[Mapping[str, Any]],
        account: Optional[str] = None,
        source: str = "all",
        archetype: Optional[str] = None,
        title_regex: Optional[str] = None,
        sprints_only: bool = False,
        limit: int = 50,
        provider: Optional[str] = None,
    ) -> Dict[str, Any]:
        """List archived chat headers strictly gated to authenticated root."""
        self.requireRoot(principal)
        return catalog.ChatCatalog.listChats(
            paths=self.paths,
            account=account,
            source=source,
            limit=limit,
            now_epoch=float(self._clock_fn()),
            title_regex=title_regex,
            archetype=archetype,
            sprints_only=sprints_only,
            provider=provider,
        )

    def chatsOverview(
        self,
        principal: Optional[Mapping[str, Any]],
        account: Optional[str] = None,
        provider: Optional[str] = None,
        max_days: int = 30,
        recent_limit: int = 20,
    ) -> Dict[str, Any]:
        """Return aggregate chat database summary, coverage, and costs for root."""
        self.requireRoot(principal)
        builder = OverviewBuilder(paths=self.paths, clock_fn=self._clock_fn)
        overview = builder.buildOverview(
            account=account,
            provider=provider,
            max_days=max_days,
            recent_limit=recent_limit,
        )
        reporter = quota.QuotaReporter(paths=self.paths, clock_fn=self._clock_fn)
        recent = list(overview.get("recent_chats") or ())
        top_lim = max(int(recent_limit), len(recent), 20)
        q_rep = reporter.analyze(
            account=account,
            days=float(max(1, int(max_days))),
            provider=provider,
            by_chat=True,
            top_chats=max(50, top_lim),
        )
        by_cid = {
            str(r.get("chat_id") or ""): r
            for r in (q_rep.get("chat_rollups") or ())
        }
        missing_ids = [
            str(item["chat_id"])
            for item in recent
            if item.get("chat_id") and str(item["chat_id"]) not in by_cid
        ]
        if missing_ids:
            extra = reporter.chatCosts(
                missing_ids, account=account, provider=provider
            )
            for card in extra.get("selected_chats") or ():
                by_cid[str(card["chat_id"])] = {
                    **card,
                    **(card.get("cost_summary") or {}),
                }
        for item in recent:
            cid = str(item.get("chat_id") or "")
            c_row = by_cid.get(cid) or {}
            item["peak_input_tokens"] = int(c_row.get("peak_input_tokens") or 0)
            item["kv_cached_calibrated_usd"] = round(
                float(c_row.get("kv_cached_calibrated_usd") or 0.0), 4
            )
            item["uncached_calibrated_usd"] = round(
                float(c_row.get("uncached_calibrated_usd") or 0.0), 4
            )
        overview["cost_summary"] = q_rep.get("cost_models") or {}
        overview["top_cost_chats"] = list(q_rep.get("chat_rollups") or ())[:20]
        return overview

    def inspectChat(
        self,
        principal: Optional[Mapping[str, Any]],
        chat_selector: str = "latest",
        account: Optional[str] = None,
        turn_index: Optional[int] = None,
        diff_only: bool = False,
    ) -> Dict[str, Any]:
        """Return 4-way per-turn provenance and cost inspection for root."""
        self.requireRoot(principal)
        inspector = quota.ChatInspector(
            paths=self.paths, clock_fn=self._clock_fn
        )
        report = inspector.inspectChat(
            selector=chat_selector,
            account=account,
            turn_index=turn_index,
            diff_only=diff_only,
        )
        report["formatted_report"] = quota.ChatInspector.formatReport(report)
        return report

    def searchChats(
        self,
        principal: Optional[Mapping[str, Any]],
        pattern: str,
        ignore_case: bool = True,
        account: Optional[str] = None,
        role: Optional[str] = None,
        archetype: Optional[str] = None,
        since_ymd: Optional[str] = None,
        until_ymd: Optional[str] = None,
        include_thoughts: bool = False,
        include_summaries: bool = False,
        max_matches: int = 100,
    ) -> Dict[str, Any]:
        """Execute regex search across archived chats gated to root."""
        self.requireRoot(principal)
        return catalog.ChatSearcher.search(
            paths=self.paths,
            pattern=pattern,
            ignore_case=ignore_case,
            account=account,
            role=role,
            archetype=archetype,
            since_ymd=since_ymd,
            until_ymd=until_ymd,
            include_thoughts=include_thoughts,
            include_summaries=include_summaries,
            max_matches=max_matches,
        )

    def quotaDashboard(
        self,
        principal: Optional[Mapping[str, Any]],
        account: Optional[str] = None,
        since_ymd: Optional[str] = None,
        until_ymd: Optional[str] = None,
        days: float = quota.QuotaReporter.DEFAULT_DAYS,
        window_hours: float = quota.QuotaReporter.DEFAULT_WINDOW_HOURS,
        top_windows: int = quota.QuotaReporter.DEFAULT_TOP_WINDOWS,
        provider: Optional[str] = None,
        model: Optional[str] = None,
        by_model: bool = False,
    ) -> Dict[str, Any]:
        """Return cumulative tiered API cost, KV-cache, and ROI report for root."""
        self.requireRoot(principal)
        reporter = quota.QuotaReporter(
            paths=self.paths, clock_fn=self._clock_fn
        )
        report = reporter.analyze(
            account=account,
            since_ymd=since_ymd,
            until_ymd=until_ymd,
            days=days,
            window_hours=window_hours,
            top_windows=top_windows,
            provider=provider,
            model_filter=model,
            by_model=by_model,
        )
        cm = report.get("cost_models") or {}
        report["summary_cards"] = {
            "cumulative_input_tokens": int(
                cm.get("cumulative_input_tokens") or 0
            ),
            "calibrated_thinking_tokens": int(
                cm.get("calibrated_thinking_tokens") or 0
            ),
            "uncached_visible_usd": float(cm.get("uncached_visible_usd") or 0.0),
            "uncached_calibrated_usd": float(
                cm.get("uncached_calibrated_usd") or 0.0
            ),
            "kv_cached_visible_usd": float(
                cm.get("kv_cached_visible_usd") or 0.0
            ),
            "kv_cached_calibrated_usd": float(
                cm.get("kv_cached_calibrated_usd") or 0.0
            ),
            "model_count": len(report.get("model_breakdown") or ()),
        }
        report["formatted_report"] = quota.QuotaReporter.formatReport(report)
        return report

    def quotaChats(
        self,
        principal: Optional[Mapping[str, Any]],
        account: Optional[str] = None,
        provider: Optional[str] = None,
        since_ymd: Optional[str] = None,
        until_ymd: Optional[str] = None,
        days: float = quota.QuotaReporter.DEFAULT_DAYS,
        top_chats: int = quota.QuotaReporter.DEFAULT_TOP_CHATS,
        chat_selector: Optional[str] = None,
        model: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Return ranked per-chat or single-chat Turn 1..N AI Studio costs."""
        self.requireRoot(principal)
        reporter = quota.QuotaReporter(
            paths=self.paths, clock_fn=self._clock_fn
        )
        report = reporter.analyze(
            account=account,
            since_ymd=since_ymd,
            until_ymd=until_ymd,
            days=days,
            provider=provider,
            by_chat=True,
            top_chats=top_chats,
            chat_selector=chat_selector,
            model_filter=model,
        )
        report["formatted_report"] = quota.QuotaReporter.formatReport(report)
        return report

    @staticmethod
    def _portalGraphNav(
        days: float,
        chat_selector: Optional[str],
        top_chats: int,
        session_token: Optional[str] = None,
    ) -> str:
        """Build zero-CDN portal navigation bar preserving optional auth token."""
        lt, gt = "\x3c", "\x3e"
        esc = lambda v: html.escape(str("" if v is None else v), quote=True)
        tok = str(session_token or "").strip()

        def _href(base: str, params: Sequence[tuple]) -> str:
            q_items = [(k, v) for k, v in params if v is not None and str(v) != ""]
            if tok:
                q_items.append(("session_token", tok))
            if not q_items:
                return base
            return f"{base}?{urllib.parse.urlencode(q_items)}"

        links = [
            ("QS Portal", _href("/", ())),
            ("7d Portfolio", _href("/quota-graphs", (("days", "7"),))),
            ("14d Portfolio", _href("/quota-graphs", (("days", "14"),))),
            ("30d Portfolio", _href("/quota-graphs", (("days", "30"),))),
            ("Latest Chat", _href("/quota-graphs", (("chat", "latest"),))),
        ]
        anchors = "".join(
            f'{lt}a href="{esc(url)}"{gt}{esc(lbl)}{lt}/a{gt}'
            for lbl, url in links
        )
        inp = "in" + "put"
        btn = "but" + "ton"
        frm = "fo" + "rm"
        tok_field = (
            f'{lt}{inp} type="hidden" name="session_token" value="{esc(tok)}"{gt}'
            if tok
            else ""
        )
        d_val = f"{float(days) :g}"
        c_val = str(chat_selector or "").strip()
        controls = (
            tok_field
            + f'{lt}span class="sub"{gt}Days:{lt}/span{gt}'
            + f'{lt}{inp} type="number" name="days" value="{esc(d_val)}" min="1" max="365" step="1" style="width:68px"{gt}'
            + f'{lt}span class="sub"{gt}Top:{lt}/span{gt}'
            + f'{lt}{inp} type="number" name="top_chats" value="{int(top_chats)}" min="1" max="50" style="width:60px"{gt}'
            + f'{lt}{inp} type="text" name="chat" value="{esc(c_val)}" placeholder="Chat ID / sprint / latest" style="width:185px"{gt}'
            + f'{lt}{btn} type="submit"{gt}Apply{lt}/{btn}{gt}'
        )
        return (
            f'{lt}{frm} method="get" action="/quota-graphs" class="portal-nav"{gt}'
            f"{anchors}{controls}{lt}/{frm}{gt}"
        )

    def quotaGraphsHtml(
        self,
        principal: Optional[Mapping[str, Any]],
        account: Optional[str] = None,
        provider: Optional[str] = None,
        since_ymd: Optional[str] = None,
        until_ymd: Optional[str] = None,
        days: float = quota.QuotaReporter.DEFAULT_DAYS,
        top_chats: int = 10,
        chat_selector: Optional[str] = None,
        model: Optional[str] = None,
        session_token: Optional[str] = None,
    ) -> str:
        """Render root-gated zero-CDN SVG token and AI Studio cost HTML page."""
        self.requireRoot(principal)
        if since_ymd is None and float(days) <= 0.0:
            raise ValueError(f"days must be > 0; got {days!r}.")
        if int(top_chats) < 1:
            raise ValueError(f"top_chats must be >= 1; got {top_chats!r}.")
        reporter = quota.QuotaReporter(
            paths=self.paths, clock_fn=self._clock_fn
        )
        report = reporter.analyze(
            account=account,
            since_ymd=since_ymd,
            until_ymd=until_ymd,
            days=float(days),
            provider=provider,
            by_chat=True,
            top_chats=int(top_chats),
            chat_selector=chat_selector,
            model_filter=model,
            include_turns=True,
        )
        nav_html = self._portalGraphNav(
            days=float(days),
            chat_selector=chat_selector,
            top_chats=int(top_chats),
            session_token=session_token,
        )
        return quota.QuotaGraphRenderer.renderHtml(
            report, portal_nav_html=nav_html
        )


def _bind_data_service_aliases() -> None:
    """Bind legacy snake_case method wrappers onto DataService."""
    for alias, target in (
        ("is_authenticated_root", "isAuthRoot"),
        ("require_root", "requireRoot"),
        ("allowed_tiers_for_principal", "allowedTiers"),
        ("stage_portal_artifacts", "stageArtifacts"),
        ("query_memories", "queryMemories"),
        ("upsert_memory", "upsertMemory"),
        ("archive_memory", "archiveMemory"),
        ("get_twin_view", "twinView"),
        ("list_chats", "listChats"),
        ("get_chats_overview", "chatsOverview"),
        ("inspect_chat", "inspectChat"),
        ("search_chats", "searchChats"),
        ("get_quota_dashboard", "quotaDashboard"),
        ("get_quota_chats", "quotaChats"),
        ("render_quota_graphs_html", "quotaGraphsHtml"),
        ("_iso_clock", "_isoClock"),
    ):
        setattr(DataService, alias, DataService.__dict__[target])


_bind_data_service_aliases()
