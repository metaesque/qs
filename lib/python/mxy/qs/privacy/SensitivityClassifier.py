"""Non-destructive read-time privacy and NSFW tier overlay classifier."""

import json
from pathlib import Path
import re
from typing import Any, Dict, Iterable, List, Mapping, Optional, Pattern, Tuple
from urllib.parse import urlparse

from mxy import qs  # Paths


class SensitivityClassifier:
    """Assigns PUBLIC < PERSONAL < CONFIDENTIAL < SENSITIVE tiers read-only."""

    TIER_PUBLIC = "public"
    TIER_PERSONAL = "personal"
    TIER_CONFIDENTIAL = "confidential"
    TIER_SENSITIVE = "sensitive"
    FILTER_ALL = "all"

    TIERS: Tuple[str, ...] = (
        TIER_PUBLIC,
        TIER_PERSONAL,
        TIER_CONFIDENTIAL,
        TIER_SENSITIVE,
    )
    VALID_FILTERS: Tuple[str, ...] = (*TIERS, FILTER_ALL)
    TIER_RANK: Dict[str, int] = {
        TIER_PUBLIC: 0,
        TIER_PERSONAL: 1,
        TIER_CONFIDENTIAL: 2,
        TIER_SENSITIVE: 3,
    }
    TIER_ALIASES: Dict[str, str] = {
        "public": TIER_PUBLIC,
        "community": TIER_PERSONAL,
        "family": TIER_PERSONAL,
        "trusted": TIER_PERSONAL,
        "private": TIER_PERSONAL,
        "personal": TIER_PERSONAL,
        "confidential": TIER_CONFIDENTIAL,
        "opsec": TIER_CONFIDENTIAL,
        "advisor": TIER_CONFIDENTIAL,
        "sensitive": TIER_SENSITIVE,
        "nsfw": TIER_SENSITIVE,
    }

    DEFAULT_SCOPE_TIERS: Dict[str, str] = {
        "sensitive@example.com": TIER_SENSITIVE,
        "ryder": TIER_SENSITIVE,
        "adult_sub": TIER_SENSITIVE,
        "xweb": TIER_SENSITIVE,
        "xweb2": TIER_SENSITIVE,
        "anastasia": TIER_CONFIDENTIAL,
        "ccs": TIER_CONFIDENTIAL,
        "sunlife": TIER_CONFIDENTIAL,
        "vanguard": TIER_CONFIDENTIAL,
        "wade@hq.example.com": TIER_PERSONAL,
        "operator@example.com": TIER_PERSONAL,
        "primary": TIER_PERSONAL,
        "blockpower": TIER_PERSONAL,
        "peridot": TIER_PERSONAL,
    }
    DEFAULT_STREAM_TIERS: Dict[str, str] = {
        "chrome": TIER_PERSONAL,
    }

    _URL_RE = re.compile(r"https?://[^\s<>\"')]+", re.IGNORECASE)
    _PATH_KEYS = ("path", "file_path", "filepath", "cwd", "dir", "media_path")
    _URL_KEYS = ("url", "href", "domain", "host_domain", "site")

    def __init__(
        self,
        config_path: Optional[str | Path] = None,
        rules: Optional[Mapping[str, Any]] = None,
    ) -> None:
        """Load built-in scope defaults merged with optional git-isolated JSON."""
        self.config_path: Optional[Path] = (
            Path(config_path).expanduser().resolve()
            if config_path is not None
            else None
        )
        self.config_loaded: bool = False
        self.scope_tiers: Dict[str, str] = dict(self.DEFAULT_SCOPE_TIERS)
        self.domain_tiers: Dict[str, str] = {}
        self.path_prefixes: List[Tuple[str, str]] = []
        self.keyword_patterns: List[Tuple[Pattern[str], str, str]] = []
        self.stream_defaults: Dict[str, str] = dict(self.DEFAULT_STREAM_TIERS)

        if self.config_path is not None and self.config_path.is_file():
            raw = self._readJsonConfig(self.config_path)
            self._applyRules(raw)
            self.config_loaded = True
        if rules is not None:
            self._applyRules(rules)

    @classmethod
    def fromPaths(
        cls,
        paths: Optional[Any] = None,
        config_path: Optional[str | Path] = None,
    ) -> "SensitivityClassifier":
        """Build a classifier anchored to Paths.privacyConfigPath()."""
        eff_paths = paths if paths is not None else qs.Paths()
        cfg = config_path if config_path is not None else eff_paths.privacyConfigPath()
        return cls(config_path=cfg)

    @classmethod
    def normalizeTier(cls, raw_tier: Any) -> str:
        """Normalize a tier or legacy privacy label to a canonical tier."""
        cleaned = str(raw_tier or "").strip().lower()
        mapped = cls.TIER_ALIASES.get(cleaned)
        if mapped is None:
            raise ValueError(
                f"Unknown sensitivity tier {raw_tier!r}; expected {cls.TIERS}."
            )
        return mapped

    @classmethod
    def normalizeFilter(cls, raw_filter: Any) -> str:
        """Normalize a --max-tier CLI filter including 'all'."""
        cleaned = str(raw_filter or "").strip().lower()
        if cleaned == cls.FILTER_ALL:
            return cls.FILTER_ALL
        return cls.normalizeTier(cleaned)

    @classmethod
    def tierRank(cls, tier: str) -> int:
        """Return integer ordering rank for a canonical tier."""
        return cls.TIER_RANK[cls.normalizeTier(tier)]

    @classmethod
    def isAllowed(cls, tier: str, max_tier: str = TIER_PERSONAL) -> bool:
        """Return True when tier is at or below max_tier (or max_tier=='all')."""
        eff_max = cls.normalizeFilter(max_tier)
        if eff_max == cls.FILTER_ALL:
            return True
        return cls.tierRank(tier) <= cls.tierRank(eff_max)

    @classmethod
    def templateConfig(cls) -> Dict[str, Any]:
        """Return starter JSON template for ~/.config/wmc/qs/privacy.json."""
        return {
            "scope_tiers": {
                "example_private_profile": cls.TIER_SENSITIVE,
                "example_client_scope": cls.TIER_CONFIDENTIAL,
            },
            "domain_tiers": {
                "example-private.invalid": cls.TIER_SENSITIVE,
                "banking.example.invalid": cls.TIER_CONFIDENTIAL,
            },
            "path_prefixes": {
                "/Users/alice/PrivateMedia": cls.TIER_SENSITIVE,
            },
            "keyword_patterns": [
                {"pattern": "\\bconfidential-project\\b", "tier": cls.TIER_CONFIDENTIAL}
            ],
            "stream_defaults": {
                "bash": cls.TIER_PERSONAL,
            },
        }

    @staticmethod
    def _readJsonConfig(path: Path) -> Mapping[str, Any]:
        """Parse and validate root dict of a JSON privacy rules file."""
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid privacy JSON at {path}: {exc}") from exc
        if not isinstance(loaded, Mapping):
            raise ValueError(f"Privacy config at {path} must be a JSON object.")
        return loaded

    def _applyRules(self, rules: Mapping[str, Any]) -> None:
        """Merge user scope, domain, path, keyword, and stream rules."""
        for k, v in (rules.get("scope_tiers") or {}).items():
            key = str(k or "").strip().lower()
            if key:
                self.scope_tiers[key] = self.normalizeTier(v)
        for k, v in (rules.get("domain_tiers") or {}).items():
            dom = self._normDomain(str(k or ""))
            if dom:
                self.domain_tiers[dom] = self.normalizeTier(v)
        for k, v in (rules.get("path_prefixes") or {}).items():
            pref = self._normPath(str(k or ""))
            if pref:
                self.path_prefixes.append((pref, self.normalizeTier(v)))
        self.path_prefixes.sort(key=lambda item: len(item[0]), reverse=True)
        for k, v in (rules.get("stream_defaults") or {}).items():
            slug = str(k or "").strip().lower()
            if slug:
                self.stream_defaults[slug] = self.normalizeTier(v)
        self._loadKeywords(rules.get("keyword_patterns"))

    def _loadKeywords(self, raw_kw: Any) -> None:
        """Compile keyword regex rules from list-of-dicts or tier-to-list map."""
        if not raw_kw:
            return
        if isinstance(raw_kw, Mapping):
            for tier_k, pats in raw_kw.items():
                tier = self.normalizeTier(tier_k)
                for pat in pats or ():
                    self._addPattern(str(pat), tier)
            return
        for item in raw_kw:
            if not isinstance(item, Mapping):
                continue
            pat = str(item.get("pattern") or "").strip()
            if pat:
                self._addPattern(pat, self.normalizeTier(item.get("tier")))

    def _addPattern(self, raw_pat: str, tier: str) -> None:
        """Compile one case-insensitive regex rule and append to table."""
        try:
            compiled = re.compile(raw_pat, re.IGNORECASE)
        except re.error as exc:
            raise ValueError(f"Invalid privacy regex {raw_pat!r}: {exc}") from exc
        self.keyword_patterns.append((compiled, tier, raw_pat))

    @staticmethod
    def _normDomain(raw: str) -> str:
        """Extract lowercase hostname from a domain string or URL."""
        txt = str(raw or "").strip().lower()
        if not txt:
            return ""
        if "://" in txt:
            host = (urlparse(txt).hostname or "").strip().lower()
        else:
            host = txt.split("/", 1)[0].split(":", 1)[0].strip().lower()
        return host[4:] if host.startswith("www.") else host

    @staticmethod
    def _normPath(raw: str) -> str:
        """Normalize a filesystem path string to lowercase POSIX slashes."""
        txt = str(raw or "").strip().replace("\\", "/")
        if not txt:
            return ""
        return txt.rstrip("/").lower()

    def _matchDomain(self, domain: str) -> Optional[Tuple[str, str]]:
        """Match exact or parent-suffix domain rule, returning (rule, tier)."""
        dom = self._normDomain(domain)
        if not dom:
            return None
        best_tier: Optional[str] = None
        best_rule = ""
        for rule_dom, tier in self.domain_tiers.items():
            if dom == rule_dom or dom.endswith(f".{rule_dom}"):
                if best_tier is None or self.tierRank(tier) > self.tierRank(best_tier):
                    best_tier, best_rule = tier, rule_dom
        return (best_rule, best_tier) if best_tier is not None else None

    def _matchPath(self, raw_path: str) -> Optional[Tuple[str, str]]:
        """Match normalized path against configured path prefixes."""
        norm = self._normPath(raw_path)
        if not norm:
            return None
        best_tier: Optional[str] = None
        best_pref = ""
        for pref, tier in self.path_prefixes:
            if norm == pref or norm.startswith(f"{pref}/") or f"/{pref}/" in f"/{norm}/":
                if best_tier is None or self.tierRank(tier) > self.tierRank(best_tier):
                    best_tier, best_pref = tier, pref
        return (best_pref, best_tier) if best_tier is not None else None

    def _extractSignals(self, event: Mapping[str, Any]) -> Tuple[List[str], List[str], str]:
        """Collect read-only domains, paths, and searchable text from event."""
        domains: List[str] = []
        paths: List[str] = []
        texts: List[str] = []
        attrs = event.get("attrs") if isinstance(event.get("attrs"), Mapping) else {}
        for src in (event, attrs):
            for k in self._URL_KEYS:
                val = src.get(k)
                if isinstance(val, str) and val.strip():
                    dom = self._normDomain(val)
                    if dom:
                        domains.append(dom)
            for k in self._PATH_KEYS:
                val = src.get(k)
                if isinstance(val, str) and val.strip():
                    paths.append(val)
        for key in ("title", "text_body", "entity_ref"):
            val = event.get(key)
            if isinstance(val, str) and val.strip():
                texts.append(val)
                for m in self._URL_RE.findall(val):
                    dom = self._normDomain(m)
                    if dom:
                        domains.append(dom)
        return list(dict.fromkeys(domains)), list(dict.fromkeys(paths)), "\n".join(texts)

    def _elevate(
        self, cur: Optional[str], cand: str, reason: str, reasons: List[str]
    ) -> str:
        """Raise current tier monotonically when cand is more restrictive."""
        reasons.append(f"{reason}={cand}")
        if cur is None or self.tierRank(cand) > self.tierRank(cur):
            return cand
        return cur

    def classify(
        self,
        event: Mapping[str, Any],
        *,
        stream: str = "",
        scope: str = "",
    ) -> Dict[str, Any]:
        """Classify one event read-only and return tier, rank, and reasons."""
        eff_stream = str(stream or event.get("stream") or "").strip().lower()
        eff_scope = str(scope or event.get("scope") or event.get("account") or "").strip()
        scope_key = eff_scope.lower()
        reasons: List[str] = []
        tier: Optional[str] = None

        scope_known = scope_key in self.scope_tiers
        if scope_known:
            tier = self._elevate(tier, self.scope_tiers[scope_key], f"scope:{scope_key}", reasons)
        elif eff_stream in self.stream_defaults:
            tier = self._elevate(tier, self.stream_defaults[eff_stream], f"stream:{eff_stream}", reasons)

        raw_ev_tier = str(event.get("privacy_tier") or "").strip().lower()
        if raw_ev_tier in self.TIER_ALIASES:
            mapped = self.TIER_ALIASES[raw_ev_tier]
            if mapped in (self.TIER_CONFIDENTIAL, self.TIER_SENSITIVE):
                tier = self._elevate(tier, mapped, f"event:{raw_ev_tier}", reasons)
            elif tier is None and mapped == self.TIER_PUBLIC:
                tier = self._elevate(tier, mapped, "event:public", reasons)

        domains, paths, text_blob = self._extractSignals(event)
        for dom in domains:
            hit = self._matchDomain(dom)
            if hit is not None:
                tier = self._elevate(tier, hit[1], f"domain:{hit[0]}", reasons)
        for p_str in paths:
            hit = self._matchPath(p_str)
            if hit is not None:
                tier = self._elevate(tier, hit[1], f"path:{hit[0]}", reasons)
        if text_blob and self.keyword_patterns:
            for rx, kw_tier, raw_pat in self.keyword_patterns:
                if rx.search(text_blob):
                    tier = self._elevate(tier, kw_tier, f"keyword:{raw_pat}", reasons)

        final_tier = tier if tier is not None else self.TIER_PERSONAL
        if not reasons:
            reasons.append(f"default={final_tier}")
        return {
            "tier": final_tier,
            "rank": self.TIER_RANK[final_tier],
            "reasons": reasons,
            "stream": eff_stream,
            "scope": eff_scope,
            "scope_known": scope_known,
        }

    def classifyTier(
        self,
        event: Mapping[str, Any],
        *,
        stream: str = "",
        scope: str = "",
    ) -> str:
        """Return canonical sensitivity tier string for one event read-only."""
        return str(self.classify(event, stream=stream, scope=scope)["tier"])

    def filterEvents(
        self,
        events: Iterable[Mapping[str, Any]],
        *,
        max_tier: str = TIER_PERSONAL,
        stream: str = "",
        scope: str = "",
    ) -> Dict[str, Any]:
        """Partition events by max_tier without mutating source dictionaries."""
        eff_max = self.normalizeFilter(max_tier)
        allowed: List[Dict[str, Any]] = []
        redacted_by_stream: Dict[str, int] = {}
        tier_counts: Dict[str, int] = {t: 0 for t in self.TIERS}
        redacted_count = 0
        for ev in events:
            verdict = self.classify(ev, stream=stream, scope=scope)
            tier = verdict["tier"]
            tier_counts[tier] += 1
            if self.isAllowed(tier, eff_max):
                allowed.append({"event": ev, "privacy": verdict})
            else:
                redacted_count += 1
                s_key = verdict["stream"] or "unknown"
                redacted_by_stream[s_key] = redacted_by_stream.get(s_key, 0) + 1
        return {
            "max_tier": eff_max,
            "allowed": allowed,
            "redacted_count": redacted_count,
            "redacted_by_stream": redacted_by_stream,
            "tier_counts": tier_counts,
        }

    def isScopeKnown(self, scope: str) -> bool:
        """Return True when scope has an explicit built-in or user tier rule."""
        return str(scope or "").strip().lower() in self.scope_tiers

    def isDomainKnown(self, domain: str) -> bool:
        """Return True when domain matches a configured domain tier rule."""
        return self._matchDomain(domain) is not None

    def isPathKnown(self, path_str: str) -> bool:
        """Return True when path_str matches a configured path prefix rule."""
        return self._matchPath(path_str) is not None
