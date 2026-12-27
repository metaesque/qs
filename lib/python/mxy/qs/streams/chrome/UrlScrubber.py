"""Pre-hash URL credential, OAuth parameter, and search-query scrubber."""

from typing import Any, Dict, List, Set, Tuple
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


class UrlScrubber:
    """Strips sensitive URL credentials and tokens while keeping search terms."""

    SENSITIVE_PARAMS = frozenset(
        {
            "rapt",
            "rart",
            "tl",
            "sidt",
            "osidt",
            "dsh",
            "token",
            "access_token",
            "id_token",
            "refresh_token",
            "oauth_token",
            "auth_token",
            "auth",
            "code",
            "state",
            "session",
            "session_id",
            "sessionid",
            "sid",
            "sig",
            "signature",
            "x-goog-signature",
            "x-amz-signature",
            "x-amz-credential",
            "x-amz-security-token",
            "api_key",
            "apikey",
            "x-api-key",
            "key",
            "password",
            "passwd",
            "pwd",
            "secret",
            "client_secret",
            "jwt",
            "csrf",
            "csrf_token",
        }
    )

    SEARCH_PARAMS: Tuple[str, ...] = ("q", "query", "p", "search_query")
    SEARCH_PARAM_SET = frozenset(SEARCH_PARAMS)
    AUTH_REDIRECT_HOST = "accounts.google.com"
    AUTH_REDIRECT_PATHS: Tuple[str, ...] = (
        "/servicelogin",
        "/interactivelogin",
        "/signin/challenge",
        "/setosid",
        "/setsid",
        "/v3/signin",
        "/accountchooser",
        "/checkcookie",
    )

    _ENGINE_MAP: Dict[str, str] = {
        "duckduckgo.com": "duckduckgo",
        "bing.com": "bing",
        "search.yahoo.com": "yahoo",
        "yahoo.com": "yahoo",
        "youtube.com": "youtube",
        "github.com": "github",
        "kagi.com": "kagi",
        "perplexity.ai": "perplexity",
        "search.brave.com": "brave",
        "pypi.org": "pypi",
        "stackoverflow.com": "stackoverflow",
    }

    @classmethod
    def isSensitiveParam(cls, name: str) -> bool:
        """Return True when query or fragment param name is sensitive."""
        cleaned = str(name or "").strip().lower()
        return bool(cleaned and cleaned in cls.SENSITIVE_PARAMS)

    @classmethod
    def isAuthRedirect(cls, url: str) -> bool:
        """Return True when url is a Google accounts.google.com auth step."""
        text = str(url or "").strip()
        if not text:
            return False
        parsed = urlsplit(text)
        host = (parsed.hostname or "").strip().lower().rstrip(".")
        if host != cls.AUTH_REDIRECT_HOST:
            return False
        path = (parsed.path or "").strip().lower()
        return any(step in path for step in cls.AUTH_REDIRECT_PATHS)

    @classmethod
    def normalizeDomain(cls, raw_url_or_host: str) -> str:
        """Extract lowercase domain stripped of leading www. and ports."""
        text = str(raw_url_or_host or "").strip()
        if not text:
            return ""
        if "://" in text:
            parsed = urlsplit(text)
            host = (parsed.hostname or "").strip().lower().rstrip(".")
        else:
            parsed = urlsplit(f"//{text}")
            host = (parsed.hostname or "").strip().lower().rstrip(".")
        if host.startswith("www.") and host.count(".") >= 2:
            host = host[4:]
        return host

    @classmethod
    def _inferEngine(cls, domain: str) -> str:
        """Map normalized search domain to a concise search engine label."""
        dom = str(domain or "").strip().lower()
        if not dom:
            return ""
        if dom == "google.com" or dom.startswith("google.") or dom.endswith(".google.com"):
            return "google"
        return cls._ENGINE_MAP.get(dom, dom)

    @staticmethod
    def _stripUserinfo(parsed: Any) -> Tuple[str, bool]:
        """Remove userinfo credentials from netloc while preserving host:port."""
        netloc = parsed.netloc or ""
        if parsed.username is None and parsed.password is None:
            return netloc.lower(), False
        host = (parsed.hostname or "").lower()
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        try:
            port = parsed.port
        except ValueError:
            port = None
        clean_netloc = f"{host}:{port}" if port is not None else host
        return clean_netloc, True

    @classmethod
    def _scrubPairs(
        cls,
        raw_pairs: str,
        redacted: Set[str],
    ) -> Tuple[str, int]:
        """Strip sensitive key-value pairs from a query or fragment string."""
        if not raw_pairs:
            return "", 0
        kept: List[Tuple[str, str]] = []
        removed = 0
        for key, val in parse_qsl(raw_pairs, keep_blank_values=True):
            if cls.isSensitiveParam(key):
                removed += 1
                redacted.add(key.strip().lower())
            else:
                kept.append((key, val))
        if removed == 0:
            return raw_pairs, 0
        return urlencode(kept, doseq=True), removed

    @classmethod
    def _scrubFragment(
        cls,
        fragment: str,
        redacted: Set[str],
    ) -> Tuple[str, int]:
        """Strip OAuth token key-value pairs inside URL hash fragments."""
        if not fragment or "=" not in fragment:
            return fragment, 0
        return cls._scrubPairs(fragment, redacted)

    @classmethod
    def extractSearch(
        cls,
        raw_url: str,
        keyword_term: str = "",
    ) -> Dict[str, str]:
        """Extract genuine search query from keyword term or URL search params."""
        domain = cls.normalizeDomain(raw_url)
        engine = cls._inferEngine(domain)
        kw_clean = " ".join(str(keyword_term or "").split())
        if kw_clean:
            return {
                "query": kw_clean,
                "param": "keyword_search_terms",
                "engine": engine,
            }

        text = str(raw_url or "").strip()
        if not text:
            return {"query": "", "param": "", "engine": ""}
        parsed = urlsplit(text)
        if not parsed.query:
            return {"query": "", "param": "", "engine": ""}

        pairs = parse_qsl(parsed.query, keep_blank_values=False)
        by_lower: Dict[str, str] = {}
        for key, val in pairs:
            lk = key.strip().lower()
            if lk in cls.SEARCH_PARAM_SET and lk not in by_lower:
                cleaned = " ".join(val.split())
                if cleaned:
                    by_lower[lk] = cleaned

        for pref in cls.SEARCH_PARAMS:
            if pref in by_lower:
                return {
                    "query": by_lower[pref],
                    "param": pref,
                    "engine": engine,
                }
        return {"query": "", "param": "", "engine": ""}

    @classmethod
    def scrubUrl(
        cls,
        raw_url: str,
        keyword_term: str = "",
    ) -> Dict[str, Any]:
        """Scrub credentials, sensitive params, and OAuth fragments from URL."""
        text = str(raw_url or "").strip()
        if not text:
            return {
                "url": "",
                "scheme": "",
                "domain": "",
                "path": "",
                "search_query": "",
                "search_param": "",
                "search_engine": "",
                "is_auth_redirect": False,
                "redacted_count": 0,
                "redacted_params": [],
            }

        parsed = urlsplit(text)
        scheme = (parsed.scheme or "").lower()
        redacted: Set[str] = set()
        red_count = 0

        clean_netloc, had_userinfo = cls._stripUserinfo(parsed)
        if had_userinfo:
            red_count += 1
            redacted.add("userinfo")

        clean_query, q_removed = cls._scrubPairs(parsed.query, redacted)
        red_count += q_removed

        clean_frag, f_removed = cls._scrubFragment(parsed.fragment, redacted)
        red_count += f_removed

        clean_url = urlunsplit(
            (scheme, clean_netloc, parsed.path, clean_query, clean_frag)
        )
        domain = cls.normalizeDomain(clean_url)
        search = cls.extractSearch(clean_url, keyword_term=keyword_term)

        return {
            "url": clean_url,
            "scheme": scheme,
            "domain": domain,
            "path": parsed.path or "",
            "search_query": search["query"],
            "search_param": search["param"],
            "search_engine": search["engine"],
            "is_auth_redirect": cls.isAuthRedirect(clean_url),
            "redacted_count": red_count,
            "redacted_params": sorted(redacted),
        }
