"""QS Borg web portal server mounting Story Weaver, Memories, Chats, and Quota."""

import argparse
import http.server
import json
import os
from pathlib import Path
import re
import time
from typing import Any, Callable, Dict, Iterator, List, Mapping, Optional, Sequence, Tuple
import urllib.parse

from .ActionRunner import ActionRunner
from .DataService import DataService
from .WebCli import WebCli
from mxy import qs  # Paths
from mxy.core import web as common_web  # BlobStoreAdapter, BorgWebServer, OidcAndMagicLinkAuth, RolePolicyEngine

_BlobStore = getattr(
    common_web.BlobStoreAdapter,
    "BlobStoreAdapter",
    common_web.BlobStoreAdapter,
)
_BorgServer = getattr(
    common_web.BorgWebServer,
    "BorgWebServer",
    common_web.BorgWebServer,
)
_OidcAuth = getattr(
    common_web.OidcAndMagicLinkAuth,
    "OidcAndMagicLinkAuth",
    common_web.OidcAndMagicLinkAuth,
)
_RolePolicy = getattr(
    common_web.RolePolicyEngine,
    "RolePolicyEngine",
    common_web.RolePolicyEngine,
)


class WebServer:
    """Serves qs/web SPA assets, Borg RBAC routes, and root-gated QS APIs."""

    VERSION = "0.7.0"
    ENV_SECRET_KEY = "WMC_WEB_SECRET_KEY"
    ENV_ROOT_EMAIL = "WMC_QS_ROOT_EMAIL"
    DEFAULT_PORT = 7704
    LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1", "[::1]"})
    CLOUD_RUN_ENV_KEYS = (
        "K_SERVICE",
        "K_REVISION",
        "K_CONFIGURATION",
        "CLOUD_RUN_JOB",
    )
    FORWARDED_HEADERS = (
        "x-forwarded-for",
        "x-real-ip",
        "forwarded",
        "cf-connecting-ip",
        "fly-client-ip",
        "true-client-ip",
    )
    CHAT_INSPECT_RE = re.compile(r"^/api/chats/([^/]+)/inspect$")

    def __init__(
        self, paths: Optional[Any] = None, data_service: Optional[Any] = None,
        blob_store: Optional[Any] = None, policy: Optional[Any] = None,
        auth: Optional[Any] = None, secret_key: Optional[str] = None,
        root_emails: Sequence[str] = ("operator@example.com",),
        web_root: Optional[str | Path] = None,
        cli_runner: Optional[Callable[[List[str], float], Tuple[int, str, str]]] = None,
        clock_fn: Callable[[], float] = time.time, stage_on_init: bool = False,
        local_root: bool = False, bind_host: str = "127.0.0.1",
        environ: Optional[Mapping[str, str]] = None,
    ) -> None:
        """Bind Paths, RBAC auth, DataService, and BorgWebServer."""
        self.paths = paths if paths is not None else qs.Paths()
        self._clock_fn: Callable[[], float] = clock_fn
        self._environ: Mapping[str, str] = os.environ if environ is None else environ
        self.bind_host: str = str(bind_host or "127.0.0.1").strip()
        self.local_root: bool = bool(local_root)
        if self.local_root:
            self.validateLocalBind(self.bind_host, self._environ)

        roots = [str(e).strip() for e in root_emails if e and str(e).strip()]
        self.root_email: str = roots[0] if roots else "operator@example.com"
        self.policy = policy if policy is not None else self.defaultPolicy(root_emails)
        eff_blob = blob_store or _BlobStore(self.paths.portalBundleDir())
        self.data_service = data_service or DataService(
            paths=self.paths, blob_store=eff_blob, policy=self.policy, clockFn=self._clock_fn
        )
        eff_secret = secret_key or self._environ.get(self.ENV_SECRET_KEY) or os.urandom(24).hex()
        self.auth = auth or _OidcAuth(
            secret_key=eff_secret, policy=self.policy, clock_fn=self._clock_fn, allow_anonymous_public=True
        )
        eff_web = Path(web_root).expanduser().resolve() if web_root else self.paths.webDir()
        self._initBorg(eff_web, cli_runner, stage_on_init)

    def _initBorg(
        self, eff_web_root: Path,
        cli_runner: Optional[Callable[[List[str], float], Tuple[int, str, str]]],
        stage_on_init: bool,
    ) -> None:
        """Mount BorgWebServer, register default actions, and stage bundle."""
        freshness = (
            self.paths.memoriesPath(), self.paths.memoryMdPath(),
            self.paths.storiesMdPath(), self.paths.twinDir() / "catalog.json",
        )
        self.borg = _BorgServer(
            project_name="qs", projects_root=self.paths.projects_root, web_root=eff_web_root,
            blob_store=self.data_service.blob_store, auth=self.auth, policy=self.policy,
            version=self.VERSION, catalog_key=DataService.CATALOG_BLOB_KEY,
            freshness_paths=freshness, cli_runner=cli_runner, clock_fn=self._clock_fn,
        )
        self.action_runner = ActionRunner(
            paths=self.paths, data_service=self.data_service, borg=self.borg, cli_runner=cli_runner
        )
        self.action_runner.registerDefaults()
        if stage_on_init:
            self.data_service.stageArtifacts(compile_missing=True)

    @classmethod
    def defaultPolicy(
        cls, root_emails: Sequence[str] = ("operator@example.com",)
    ) -> Any:
        """Build default QS RolePolicyEngine with root operator bindings."""
        engine = _RolePolicy()
        env_root = os.environ.get(cls.ENV_ROOT_EMAIL, "").strip()
        all_roots = list(root_emails) + ([env_root] if env_root else [])
        for email in all_roots:
            if email and str(email).strip():
                engine.bind_user(str(email).strip(), ("root",))
        return engine

    @classmethod
    def validateLocalBind(
        cls, host: str, environ: Optional[Mapping[str, str]] = None
    ) -> str:
        """Enforce loopback-only bind host and reject Cloud Run fail-closed."""
        env = os.environ if environ is None else environ
        for env_key in cls.CLOUD_RUN_ENV_KEYS:
            if str(env.get(env_key) or "").strip():
                raise ValueError(
                    f"Refusing --local-root when managed runtime variable {env_key} is set."
                )
        norm_host = str(host or "").strip().lower()
        if norm_host not in cls.LOOPBACK_HOSTS:
            raise ValueError(
                f"Refusing --local-root on non-loopback host {host!r}; use 127.0.0.1 or localhost."
            )
        return norm_host

    @classmethod
    def _isLoopbackPeer(cls, peer_host: Optional[str]) -> bool:
        """Return True iff peer socket address resolves to local loopback."""
        clean = str(peer_host or "").strip().lower()
        if clean.startswith("::ffff:"):
            clean = clean[7 : ]
        return clean in cls.LOOPBACK_HOSTS

    @classmethod
    def _isLoopbackHostHdr(cls, raw_host_hdr: str) -> bool:
        """Validate HTTP Host header against non-loopback DNS rebinding."""
        val = str(raw_host_hdr or "").strip().lower()
        if not val:
            return True
        if val.startswith("["):
            end_idx = val.find("]")
            host_only = val[ : end_idx + 1] if end_idx != -1 else val
        else:
            host_only = val.split(":", 1)[0].strip()
        return host_only in cls.LOOPBACK_HOSTS

    def _hasExplicitCreds(
        self,
        norm_hdrs: Mapping[str, str],
        query_params: Optional[Mapping[str, Any]],
    ) -> bool:
        """Return True when request carries Bearer, cookie, or query tokens."""
        if norm_hdrs.get("authorization", "").strip():
            return True
        cookie_raw = norm_hdrs.get("cookie", "")
        for chunk in cookie_raw.split(";"):
            if (
                "=" in chunk
                and chunk.split("=", 1)[0].strip() == self.auth.cookie_name
            ):
                return True
        q_map = query_params or {}
        for key in ("session_token", "token", "preview_token", "preview"):
            val = q_map.get(key)
            if isinstance(val, list) and any(str(x).strip() for x in val):
                return True
            if isinstance(val, str) and val.strip():
                return True
        return False

    def _allowLocalRoot(
        self,
        norm_hdrs: Mapping[str, str],
        query_params: Optional[Mapping[str, Any]],
        client_host: Optional[str],
    ) -> bool:
        """Return True iff local_root may auto-authenticate loopback request."""
        if not self.local_root:
            return False
        if self._hasExplicitCreds(norm_hdrs, query_params):
            return False
        try:
            self.validateLocalBind(self.bind_host, self._environ)
        except ValueError:
            return False
        if not self._isLoopbackPeer(client_host):
            return False
        for fwd_key in self.FORWARDED_HEADERS:
            if norm_hdrs.get(fwd_key, "").strip():
                return False
        return self._isLoopbackHostHdr(norm_hdrs.get("host", ""))

    def issueToken(
        self,
        sub: str,
        roles: Sequence[str] = ("root",),
        ttl_sec: int = 86400,
        preview: bool = False,
    ) -> str:
        """Mint a signed session JWT or read-only preview token."""
        if preview:
            return self.auth.issue_preview_token(
                subject=sub, roles=roles, ttl_sec=ttl_sec
            )
        return self.auth.issue_session_token(
            {"sub": sub, "email": sub, "roles": list(roles)}, ttl_sec=ttl_sec
        )

    def authRequest(
        self,
        headers: Optional[Mapping[str, str]] = None,
        query_params: Optional[Mapping[str, Any]] = None,
        client_host: Optional[str] = "127.0.0.1",
    ) -> Dict[str, Any]:
        """Authenticate HTTP headers/tokens or synthesize loopback root."""
        norm_hdrs = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
        if self._allowLocalRoot(norm_hdrs, query_params, client_host):
            expanded = self.policy.expand_roles(("root",))
            r_scopes, w_scopes = self.policy.effective_scopes(expanded)
            return {
                "authenticated": True,
                "sub": self.root_email,
                "display_name": self.root_email,
                "roles": sorted(expanded),
                "read_scopes": sorted(r_scopes),
                "write_scopes": sorted(w_scopes),
                "auth_method": "local_root",
                "preview_prefix": "",
            }
        return self.auth.authenticate_request(
            headers=norm_hdrs, query_params=query_params
        )

    @staticmethod
    def _firstParam(
        query_map: Mapping[str, List[str]], key: str
    ) -> Optional[str]:
        """Extract first non-empty string value for key from parse_qs map."""
        vals = query_map.get(key)
        if not vals:
            return None
        text = str(vals[0]).strip()
        return text if text else None

    @classmethod
    def _boolParam(
        cls,
        query_map: Mapping[str, List[str]],
        key: str,
        default: bool = False,
    ) -> bool:
        """Parse boolean query parameter from urllib parse_qs output."""
        raw = cls._firstParam(query_map, key)
        if raw is None:
            return default
        return raw.lower() in ("1", "true", "yes", "on")

    def _jsonReply(
        self, status: int, payload: Any
    ) -> Tuple[int, Dict[str, str], Iterator[bytes]]:
        """Serialize payload as UTF-8 JSON HTTP response tuple."""
        encoded = (json.dumps(payload, ensure_ascii=False) + "\n").encode(
            "utf-8"
        )
        hdrs = {
            "Content-Type": "application/json; charset=utf-8",
            "Content-Length": str(len(encoded)),
            "Access-Control-Allow-Origin": self.borg.cors_origin,
        }
        return status, hdrs, iter((encoded,))

    def _htmlReply(
        self, status: int, html_doc: str, head_only: bool = False
    ) -> Tuple[int, Dict[str, str], Iterator[bytes]]:
        """Serialize UTF-8 HTML document response tuple with no-store headers."""
        encoded = html_doc.encode("utf-8")
        hdrs = {
            "Content-Type": "text/html; charset=utf-8",
            "Content-Length": str(len(encoded)),
            "Cache-Control": "no-store",
            "Access-Control-Allow-Origin": self.borg.cors_origin,
        }
        return status, hdrs, (iter((b"",)) if head_only else iter((encoded,)))

    def _requireRootErr(
        self, principal: Mapping[str, Any]
    ) -> Optional[Tuple[int, Dict[str, str], Iterator[bytes]]]:
        """Return 401 or 403 JSON tuple when principal is not root."""
        if not bool(principal.get("authenticated")):
            return self._jsonReply(
                401, {"ok": False, "error": "Authentication required."}
            )
        if not DataService.isAuthRoot(principal):
            return self._jsonReply(
                403, {"ok": False, "error": "Root role required."}
            )
        return None

    def _dispatchChatInspect(
        self,
        raw_selector: str,
        query_map: Mapping[str, List[str]],
        principal: Mapping[str, Any],
    ) -> Tuple[int, Dict[str, str], Iterator[bytes]]:
        """Dispatch root-gated /api/chats/{chat_id}/inspect requests."""
        selector = urllib.parse.unquote(raw_selector).strip()
        t_raw = self._firstParam(query_map, "turn")
        t_idx = int(t_raw) if t_raw is not None else None
        try:
            rep = self.data_service.inspectChat(
                principal=principal,
                chat_selector=selector,
                account=self._firstParam(query_map, "account"),
                turn_index=t_idx,
                diff_only=self._boolParam(query_map, "diff_only", False),
            )
            return self._jsonReply(200, rep)
        except ValueError as exc:
            msg = str(exc)
            not_found = (
                "not found" in msg.lower()
                or "no archived chats" in msg.lower()
            )
            return self._jsonReply(
                404 if not_found else 400, {"ok": False, "error": msg}
            )

    def _dispatchChatsGet(
        self, path: str, query_map: Mapping[str, List[str]], principal: Mapping[str, Any],
    ) -> Optional[Tuple[int, Dict[str, str], Iterator[bytes]]]:
        """Dispatch root-gated /api/chats/overview, list, search, inspect."""
        m_ins = self.CHAT_INSPECT_RE.match(path)
        if path not in ("/api/chats/overview", "/api/chats/list", "/api/chats/search") and m_ins is None:
            return None
        denied = self._requireRootErr(principal)
        if denied is not None:
            return denied

        if path == "/api/chats/overview":
            days = int(self._firstParam(query_map, "days") or self._firstParam(query_map, "max_days") or "30")
            r_lim = int(self._firstParam(query_map, "recent_limit") or "20")
            return self._jsonReply(
                200,
                self.data_service.chatsOverview(
                    principal=principal, account=self._firstParam(query_map, "account"),
                    provider=self._firstParam(query_map, "provider"), max_days=days, recent_limit=r_lim,
                ),
            )
        if m_ins is not None:
            return self._dispatchChatInspect(m_ins.group(1), query_map, principal)
        if path == "/api/chats/list":
            return self._jsonReply(
                200,
                self.data_service.listChats(
                    principal=principal, account=self._firstParam(query_map, "account"),
                    source=self._firstParam(query_map, "source") or "all",
                    archetype=self._firstParam(query_map, "archetype"),
                    title_regex=self._firstParam(query_map, "title"),
                    sprints_only=self._boolParam(query_map, "sprints", False),
                    limit=int(self._firstParam(query_map, "limit") or "50"),
                    provider=self._firstParam(query_map, "provider"),
                ),
            )

        pat = self._firstParam(query_map, "q") or self._firstParam(query_map, "pattern")
        if not pat:
            return self._jsonReply(400, {"ok": False, "error": "Missing search pattern 'q'."})
        return self._jsonReply(
            200,
            self.data_service.searchChats(
                principal=principal, pattern=pat,
                ignore_case=self._boolParam(query_map, "ignore_case", True),
                account=self._firstParam(query_map, "account"),
                role=self._firstParam(query_map, "role"),
                archetype=self._firstParam(query_map, "archetype"),
                since_ymd=self._firstParam(query_map, "since"),
                until_ymd=self._firstParam(query_map, "until"),
                include_thoughts=self._boolParam(query_map, "thoughts", False),
                include_summaries=self._boolParam(query_map, "summaries", False),
                max_matches=int(self._firstParam(query_map, "max_matches") or "100"),
            ),
        )

    def execAction(
        self,
        principal: Mapping[str, Any],
        action_id: str,
        payload: Optional[Mapping[str, Any]] = None,
    ) -> Tuple[int, Dict[str, Any]]:
        """Delegate root /actionz execution to ActionRunner."""
        return self.action_runner.execute(principal, action_id, payload)

    def _dispatchApiGet(
        self, path: str, query_map: Mapping[str, List[str]], principal: Mapping[str, Any],
    ) -> Tuple[int, Dict[str, str], Iterator[bytes]]:
        """Dispatch GET /api/* endpoints across auth, memories, twin, quota."""
        if path == "/api/auth/whoami":
            p_info = {
                "authenticated": bool(principal.get("authenticated")),
                "sub": str(principal.get("sub") or "anonymous"),
                "roles": list(principal.get("roles") or ()),
                "auth_method": str(principal.get("auth_method") or "anonymous"),
            }
            return self._jsonReply(200, {
                "ok": True, "is_root": DataService.isAuthRoot(principal),
                "local_root": bool(self.local_root),
                "allowed_tiers": self.data_service.allowedTiers(principal), "principal": p_info,
            })
        if path == "/api/memories":
            pat = self._firstParam(query_map, "q") or self._firstParam(query_map, "pattern")
            return self._jsonReply(200, self.data_service.queryMemories(
                principal=principal, pattern=pat, kind=self._firstParam(query_map, "kind"),
                category=self._firstParam(query_map, "category"), scope=self._firstParam(query_map, "scope"),
                story_slug=self._firstParam(query_map, "story_slug"),
                privacy_tier=self._firstParam(query_map, "privacy_tier"),
                include_archived=self._boolParam(query_map, "include_archived", False),
            ))
        if path == "/api/twin":
            try:
                return self._jsonReply(200, self.data_service.twinView(
                    principal=principal, tier=self._firstParam(query_map, "tier"),
                    artifact=self._firstParam(query_map, "artifact"),
                ))
            except PermissionError as exc:
                return self._jsonReply(401 if not principal.get("authenticated") else 403, {"ok": False, "error": str(exc)})

        chat_reply = self._dispatchChatsGet(path, query_map, principal)
        if chat_reply is not None:
            return chat_reply
        if path in ("/api/quota", "/api/quota/chats"):
            denied = self._requireRootErr(principal)
            if denied is not None:
                return denied
            if path == "/api/quota/chats":
                return self._jsonReply(200, self.data_service.quotaChats(
                    principal=principal, account=self._firstParam(query_map, "account"),
                    provider=self._firstParam(query_map, "provider"),
                    since_ymd=self._firstParam(query_map, "since"),
                    until_ymd=self._firstParam(query_map, "until"),
                    days=float(self._firstParam(query_map, "days") or "14.0"),
                    top_chats=int(self._firstParam(query_map, "top_chats") or "20"),
                    chat_selector=self._firstParam(query_map, "chat"),
                ))
            return self._jsonReply(200, self.data_service.quotaDashboard(
                principal=principal, account=self._firstParam(query_map, "account"),
                since_ymd=self._firstParam(query_map, "since"),
                until_ymd=self._firstParam(query_map, "until"),
                days=float(self._firstParam(query_map, "days") or "14.0"),
                window_hours=float(self._firstParam(query_map, "window_hours") or "5.0"),
                top_windows=int(self._firstParam(query_map, "top_windows") or "10"),
                provider=self._firstParam(query_map, "provider"),
            ))
        return self._jsonReply(404, {"error": "API endpoint not found."})

    def _dispatchApiPost(
        self, path: str, body: bytes, principal: Mapping[str, Any]
    ) -> Tuple[int, Dict[str, str], Iterator[bytes]]:
        """Dispatch root-gated POST /api/memories and archive mutations."""
        if path not in ("/api/memories", "/api/memories/archive"):
            return self._jsonReply(404, {"error": "API endpoint not found."})
        denied = self._requireRootErr(principal)
        if denied is not None:
            return denied
        try:
            payload = json.loads(body.decode("utf-8")) if body.strip() else {}
        except ValueError:
            return self._jsonReply(
                400, {"ok": False, "error": "Malformed JSON request body."}
            )
        if not isinstance(payload, Mapping):
            return self._jsonReply(
                400, {"ok": False, "error": "JSON body must be an object."}
            )

        if path == "/api/memories":
            return self._jsonReply(
                200, self.data_service.upsertMemory(principal, payload)
            )
        slug = str(payload.get("slug") or "").strip()
        if not slug:
            return self._jsonReply(
                400, {"ok": False, "error": "Missing required 'slug'."}
            )
        res = self.data_service.archiveMemory(
            principal=principal,
            slug=slug,
            scope=payload.get("scope"),
            kind=payload.get("kind"),
            archived=bool(payload.get("archived", True)),
        )
        return self._jsonReply(200, res)

    def _dispatchQuotaGraphs(
        self,
        verb: str,
        query_map: Mapping[str, List[str]],
        headers: Optional[Mapping[str, str]],
        client_host: Optional[str],
    ) -> Tuple[int, Dict[str, str], Iterator[bytes]]:
        """Dispatch root-gated GET/HEAD /quota-graphs interactive SVG page."""
        if verb not in ("GET", "HEAD"):
            return self._jsonReply(405, {"error": "Method not allowed."})
        tok_q = self._firstParam(query_map, "session_token") or self._firstParam(
            query_map, "token"
        )
        has_auth = any(
            str(k).lower() == "authorization" and str(v).strip()
            for k, v in (headers or {}).items()
        )
        eff_hdrs: Optional[Mapping[str, str]] = (
            {**(headers or {}), "Authorization": f"Bearer {tok_q}"}
            if (tok_q and not has_auth)
            else headers
        )
        try:
            principal = self.authRequest(
                headers=eff_hdrs,
                query_params=query_map,
                client_host=client_host,
            )
        except PermissionError as exc:
            return self._jsonReply(401, {"ok": False, "error": str(exc)})
        denied = self._requireRootErr(principal)
        if denied is not None:
            return denied
        try:
            days = float(self._firstParam(query_map, "days") or "14.0")
            top_c = int(self._firstParam(query_map, "top_chats") or "10")
            doc = self.data_service.quotaGraphsHtml(
                principal=principal,
                account=self._firstParam(query_map, "account"),
                provider=self._firstParam(query_map, "provider"),
                since_ymd=self._firstParam(query_map, "since"),
                until_ymd=self._firstParam(query_map, "until"),
                days=days,
                top_chats=top_c,
                chat_selector=self._firstParam(query_map, "chat"),
                model=self._firstParam(query_map, "model"),
                session_token=tok_q,
            )
            return self._htmlReply(200, doc, head_only=(verb == "HEAD"))
        except (ValueError, TypeError) as exc:
            return self._jsonReply(400, {"ok": False, "error": str(exc)})

    def dispatch(
        self,
        method: str,
        raw_target: str,
        headers: Optional[Mapping[str, str]] = None,
        body: bytes = b"",
        client_host: Optional[str] = "127.0.0.1",
    ) -> Tuple[int, Dict[str, str], Iterator[bytes]]:
        """Route HTTP requests across QS /api/*, /actionz/*, and Borg."""
        verb = str(method or "GET").upper()
        parsed = urllib.parse.urlsplit(str(raw_target or "/"))
        path = parsed.path or "/"
        query_map = urllib.parse.parse_qs(parsed.query, keep_blank_values=False)

        if path == "/quota-graphs":
            return self._dispatchQuotaGraphs(
                verb, query_map, headers, client_host
            )
        if path.startswith("/api/") or (
            path.startswith("/actionz/") and verb == "POST"
        ):
            try:
                principal = self.authRequest(
                    headers=headers,
                    query_params=query_map,
                    client_host=client_host,
                )
            except PermissionError as exc:
                return self._jsonReply(401, {"ok": False, "error": str(exc)})

            try:
                if path.startswith("/actionz/") and verb == "POST":
                    act_id = urllib.parse.unquote(
                        path[len("/actionz/") :]
                    ).strip("/")
                    parsed_body = (
                        json.loads(body.decode("utf-8")) if body.strip() else {}
                    )
                    st, res = self.execAction(principal, act_id, parsed_body)
                    return self._jsonReply(st, res)
                if verb in ("GET", "HEAD"):
                    st, r_hdrs, chunks = self._dispatchApiGet(
                        path, query_map, principal
                    )
                    return (
                        st,
                        r_hdrs,
                        (iter((b"",)) if verb == "HEAD" else chunks),
                    )
                if verb == "POST":
                    return self._dispatchApiPost(path, body, principal)
                return self._jsonReply(405, {"error": "Method not allowed."})
            except (ValueError, re.error) as exc:
                return self._jsonReply(400, {"ok": False, "error": str(exc)})

        eff_headers: Optional[Mapping[str, str]] = headers
        norm_hdrs = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
        if self._allowLocalRoot(norm_hdrs, query_map, client_host):
            tok = self.issueToken(self.root_email, ("root",), ttl_sec=300)
            eff_headers = {**(headers or {}), "Authorization": f"Bearer {tok}"}
        return self.borg.dispatch_request(
            method, raw_target, headers=eff_headers, body=body
        )

    @classmethod
    def defaultPort(
        cls, environ: Optional[Mapping[str, str]] = None
    ) -> int:
        """Return valid PORT env override in 1..65535 or DEFAULT_PORT 7704."""
        return WebCli.defaultPort(environ=environ, fallback=cls.DEFAULT_PORT)

    def createHttpServer(
        self,
        host: str = "127.0.0.1",
        port: Optional[int] = None,
        bind_and_activate: bool = True,
    ) -> http.server.ThreadingHTTPServer:
        """Create a ThreadingHTTPServer bound to WebServer.dispatch."""
        if self.local_root:
            self.validateLocalBind(host, self._environ)
        self.bind_host = str(host or "127.0.0.1").strip()
        eff_port = self.defaultPort() if port is None else int(port)
        return WebCli.createHttpServer(
            self,
            host=host,
            port=eff_port,
            bind_and_activate=bind_and_activate,
        )

    @classmethod
    def buildParser(cls) -> argparse.ArgumentParser:
        """Build zero-CWD CLI parser for qs_web.py subcommands."""
        return WebCli.buildParser(default_port=cls.defaultPort())

    @classmethod
    def runCli(cls, argv: Optional[Sequence[str]] = None) -> int:
        """Execute zero-CWD qs_web CLI subcommand via WebCli."""
        return WebCli.runCli(argv=argv, server_cls=cls)


def _bind_web_server_aliases() -> None:
    """Bind legacy snake_case method wrappers onto WebServer."""
    for alias, target in (
        ("default_policy", "defaultPolicy"), ("validate_local_root_bind", "validateLocalBind"),
        ("issue_role_token", "issueToken"), ("authenticate_request", "authRequest"),
        ("execute_portal_action", "execAction"), ("dispatch_request", "dispatch"),
        ("resolve_default_port", "defaultPort"), ("create_http_server", "createHttpServer"),
        ("build_parser", "buildParser"), ("run_cli", "runCli"),
        ("_is_loopback_peer", "_isLoopbackPeer"), ("_is_loopback_host_header", "_isLoopbackHostHdr"),
        ("_has_explicit_credentials", "_hasExplicitCreds"), ("_allow_local_root_request", "_allowLocalRoot"),
        ("_first_param", "_firstParam"), ("_bool_param", "_boolParam"),
        ("_json_reply", "_jsonReply"), ("_require_root_or_error", "_requireRootErr"),
        ("_dispatch_chats_get", "_dispatchChatsGet"), ("_dispatch_api_get", "_dispatchApiGet"),
        ("_dispatch_api_post", "_dispatchApiPost"),
    ):
        setattr(WebServer, alias, WebServer.__dict__[target])


_bind_web_server_aliases()
