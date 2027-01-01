"""Non-destructive read-time privacy and NSFW tier overlay classifier."""

import json
from pathlib import Path
import re
from typing import Any, Dict, Iterable, List, Mapping, Optional, Pattern, Set, Tuple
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
        self.scope_facets: Dict[str, List[str]] = {
            k: list(v) for k, v in self.DEFAULT_SCOPE_FACETS.items()
        }
        self.domain_tiers: Dict[str, str] = {}
        self.domain_facets: Dict[str, List[str]] = {}
        self.path_prefixes: List[Tuple[str, str]] = []
        self.keyword_patterns: List[Tuple[Pattern[str], str, str]] = []
        self.keyword_facets: Dict[str, List[str]] = {}
        self.stream_defaults: Dict[str, str] = dict(self.DEFAULT_STREAM_TIERS)

        if self.config_path is not None and self.config_path.is_file():
            raw = self._readJsonConfig(self.config_path)
            self._applyRules(raw)
            self.config_loaded = True
        if rules is not None:
            self._applyRules(rules)

    FACET_HEDONIA_EXPLICIT = "hedonia_explicit"
    FACET_HEDONIA_REFLECTIVE = "hedonia_reflective"
    FACET_RELATIONSHIPS = "relationships"
    FACET_HEALTH = "health"
    FACET_FINANCE = "finance"
    FACET_VENTURE_OPSEC = "venture_opsec"
    FACET_CREDENTIALS = "credentials"

    FACETS: Tuple[str, ...] = (
        FACET_HEDONIA_EXPLICIT,
        FACET_HEDONIA_REFLECTIVE,
        FACET_RELATIONSHIPS,
        FACET_HEALTH,
        FACET_FINANCE,
        FACET_VENTURE_OPSEC,
        FACET_CREDENTIALS,
    )
    FACET_SET = frozenset(FACETS)
    DEFAULT_SCOPE_FACETS: Dict[str, Tuple[str, ...]] = {
        "sensitive@example.com": (FACET_HEDONIA_EXPLICIT,),
        "ryder": (FACET_HEDONIA_EXPLICIT,),
        "adult_sub": (FACET_HEDONIA_EXPLICIT,),
        "xweb": (FACET_HEDONIA_EXPLICIT,),
        "xweb2": (FACET_HEDONIA_EXPLICIT,),
        "anastasia": (FACET_VENTURE_OPSEC,),
        "ccs": (FACET_VENTURE_OPSEC,),
        "sunlife": (FACET_FINANCE,),
        "vanguard": (FACET_FINANCE,),
    }
    AUDIENCE_PRESETS: Dict[str, Dict[str, Any]] = {
        "public": {
            "max_tier": TIER_PUBLIC,
            "allowed_facets": (),
            "zero_tombstone": True,
        },
        "family": {
            "max_tier": TIER_PERSONAL,
            "allowed_facets": (),
            "zero_tombstone": True,
        },
        "trusted": {
            "max_tier": TIER_CONFIDENTIAL,
            "allowed_facets": (FACET_HEDONIA_REFLECTIVE, FACET_RELATIONSHIPS),
            "zero_tombstone": True,
        },
        "root": {
            "max_tier": FILTER_ALL,
            "allowed_facets": None,
            "zero_tombstone": False,
        },
    }
    _X_PREFIX_RE = re.compile(r"^\s*(?:\[x\]|/x(?:\s|$|:))", re.IGNORECASE)
    _REFLECT_PREFIX_RE = re.compile(
        r"^\s*\[(?:private|reflect)\]", re.IGNORECASE
    )
    _QS_TIER_RE = re.compile(r"\[qs-tier:\s*([a-z_]+)\s*\]", re.IGNORECASE)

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
    def isAllowed(
        cls,
        tier: str,
        max_tier: str = TIER_PERSONAL,
        *,
        facets: Optional[Iterable[str]] = None,
        allowed_facets: Optional[Iterable[str]] = None,
    ) -> bool:
        """Return True when tier and facets satisfy max_tier and allowed_facets."""
        eff_max = cls.normalizeFilter(max_tier)
        if eff_max == cls.FILTER_ALL:
            return True
        if cls.tierRank(tier) > cls.tierRank(eff_max):
            return False
        if allowed_facets is not None and facets:
            allow_set = cls._normalizeFacets(allowed_facets, strict=False)
            ev_set = cls._normalizeFacets(facets, strict=False)
            if not ev_set.issubset(allow_set):
                return False
        return True

    @classmethod
    def resolveAudience(cls, audience: str) -> Dict[str, Any]:
        """Resolve a named audience preset into max_tier, facets, and tombstone."""
        key = str(audience or "").strip().lower()
        preset = cls.AUDIENCE_PRESETS.get(key)
        if preset is None:
            valid = tuple(sorted(cls.AUDIENCE_PRESETS.keys()))
            raise ValueError(f"Unknown audience {audience!r}; expected {valid}.")
        raw_f = preset["allowed_facets"]
        return {
            "audience": key,
            "max_tier": str(preset["max_tier"]),
            "allowed_facets": None if raw_f is None else tuple(raw_f),
            "zero_tombstone": bool(preset["zero_tombstone"]),
        }

    @classmethod
    def _normalizeFacets(cls, raw: Any, *, strict: bool = True) -> Set[str]:
        """Normalize an iterable or CSV string of orthogonal facet tags."""
        if raw is None:
            return set()
        items = raw.split(",") if isinstance(raw, str) else list(raw)
        out: Set[str] = set()
        for item in items:
            tok = str(item or "").strip().lower()
            if not tok:
                continue
            if strict and tok not in cls.FACET_SET:
                raise ValueError(
                    f"Unknown privacy facet {item!r}; expected {cls.FACETS}."
                )
            out.add(tok)
        return out

    @classmethod
    def templateConfig(cls) -> Dict[str, Any]:
        """Return starter JSON template for privacy.json rules."""
        return {
            "scope_tiers": {
                "example_private_profile": cls.TIER_SENSITIVE,
                "example_client_scope": cls.TIER_CONFIDENTIAL,
            },
            "scope_facets": {
                "example_private_profile": [cls.FACET_HEDONIA_EXPLICIT],
                "example_client_scope": [cls.FACET_VENTURE_OPSEC],
            },
            "domain_tiers": {
                "example-private.invalid": cls.TIER_SENSITIVE,
                "banking.example.invalid": cls.TIER_CONFIDENTIAL,
            },
            "domain_facets": {
                "banking.example.invalid": [cls.FACET_FINANCE],
            },
            "path_prefixes": {
                "/Users/alice/PrivateMedia": cls.TIER_SENSITIVE,
            },
            "keyword_patterns": [
                {
                    "pattern": "\\bconfidential-project\\b",
                    "tier": cls.TIER_CONFIDENTIAL,
                    "facets": [cls.FACET_VENTURE_OPSEC],
                }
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
        """Merge user scope, domain, facet, path, keyword, and stream rules."""
        for k, v in (rules.get("scope_tiers") or {}).items():
            key = str(k or "").strip().lower()
            if key:
                self.scope_tiers[key] = self.normalizeTier(v)
        for k, v in (rules.get("scope_facets") or {}).items():
            key = str(k or "").strip().lower()
            if key:
                self.scope_facets[key] = sorted(self._normalizeFacets(v))
        for k, v in (rules.get("domain_tiers") or {}).items():
            dom = self._normDomain(str(k or ""))
            if dom:
                self.domain_tiers[dom] = self.normalizeTier(v)
        for k, v in (rules.get("domain_facets") or {}).items():
            dom = self._normDomain(str(k or ""))
            if dom:
                self.domain_facets[dom] = sorted(self._normalizeFacets(v))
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
                raw_f = item.get("facets")
                if raw_f:
                    self.keyword_facets[pat] = sorted(self._normalizeFacets(raw_f))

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

    def _applyMarkers(
        self,
        event: Mapping[str, Any],
        tier: Optional[str],
        facets: Set[str],
        reasons: List[str],
    ) -> Optional[str]:
        """Apply deterministic [X], /x, [PRIVATE], [REFLECT], and [QS-TIER] floors."""
        attrs = event.get("attrs") if isinstance(event.get("attrs"), Mapping) else {}
        for src in (event, attrs):
            facets.update(self._normalizeFacets(src.get("facets"), strict=False))
        fields: List[str] = []
        for k in (
            "title",
            "text_body",
            "prompt_markdown",
            "prompt",
            "response_markdown",
            "response",
            "summary",
        ):
            val = event.get(k)
            if isinstance(val, str) and val.strip():
                fields.append(val)
        gem = attrs.get("gem_name") or event.get("gem_name")
        if isinstance(gem, str) and gem.strip():
            fields.append(gem)
        for text in fields:
            first_line = text.lstrip().splitlines()[0] if text.strip() else ""
            if self._X_PREFIX_RE.match(first_line):
                facets.add(self.FACET_HEDONIA_EXPLICIT)
                tier = self._elevate(tier, self.TIER_SENSITIVE, "marker:x", reasons)
            elif self._REFLECT_PREFIX_RE.match(first_line):
                facets.add(self.FACET_HEDONIA_REFLECTIVE)
                tier = self._elevate(
                    tier, self.TIER_CONFIDENTIAL, "marker:reflect", reasons
                )
            for match in self._QS_TIER_RE.finditer(text):
                raw_t = match.group(1).strip().lower()
                if raw_t in self.TIER_ALIASES:
                    mapped = self.TIER_ALIASES[raw_t]
                    tier = self._elevate(
                        tier, mapped, f"marker:qs_tier:{mapped}", reasons
                    )
        return tier

    @staticmethod
    def _turnEvent(
        turn: Mapping[str, Any], stream: str, scope: str
    ) -> Dict[str, Any]:
        """Project a chat turn dictionary into a read-only event for classification."""
        prompt_txt = str(
            turn.get("prompt_markdown")
            or turn.get("prompt")
            or turn.get("prompt_text")
            or ""
        )
        resp_txt = str(
            turn.get("response_markdown")
            or turn.get("response")
            or turn.get("response_text")
            or ""
        )
        return {
            "stream": stream,
            "scope": scope,
            "title": str(turn.get("title") or ""),
            "prompt_markdown": prompt_txt,
            "response_markdown": resp_txt,
            "text_body": "\n".join(p for p in (prompt_txt, resp_txt) if p),
            "privacy_tier": turn.get("privacy_tier") or "",
            "facets": turn.get("facets"),
            "attrs": turn.get("attrs") if isinstance(turn.get("attrs"), Mapping) else {},
        }

    def classify(
        self,
        event: Mapping[str, Any],
        *,
        stream: str = "",
        scope: str = "",
    ) -> Dict[str, Any]:
        """Classify one event read-only and return tier, rank, facets, and reasons."""
        eff_stream = str(stream or event.get("stream") or "").strip().lower()
        eff_scope = str(scope or event.get("scope") or event.get("account") or "").strip()
        scope_key = eff_scope.lower()
        reasons: List[str] = []
        facets: Set[str] = set()
        tier: Optional[str] = None

        scope_known = scope_key in self.scope_tiers
        if scope_known:
            tier = self._elevate(
                tier, self.scope_tiers[scope_key], f"scope:{scope_key}", reasons
            )
            facets.update(self.scope_facets.get(scope_key, ()))
        elif eff_stream in self.stream_defaults:
            tier = self._elevate(
                tier, self.stream_defaults[eff_stream], f"stream:{eff_stream}", reasons
            )

        raw_ev_tier = str(event.get("privacy_tier") or "").strip().lower()
        if raw_ev_tier in self.TIER_ALIASES:
            mapped = self.TIER_ALIASES[raw_ev_tier]
            if mapped in (self.TIER_CONFIDENTIAL, self.TIER_SENSITIVE):
                tier = self._elevate(tier, mapped, f"event:{raw_ev_tier}", reasons)
            elif tier is None and mapped == self.TIER_PUBLIC:
                tier = self._elevate(tier, mapped, "event:public", reasons)

        tier = self._applyMarkers(event, tier, facets, reasons)
        domains, paths, text_blob = self._extractSignals(event)
        for dom in domains:
            hit = self._matchDomain(dom)
            if hit is not None:
                tier = self._elevate(tier, hit[1], f"domain:{hit[0]}", reasons)
                facets.update(self.domain_facets.get(hit[0], ()))
        for p_str in paths:
            hit = self._matchPath(p_str)
            if hit is not None:
                tier = self._elevate(tier, hit[1], f"path:{hit[0]}", reasons)
        if text_blob and self.keyword_patterns:
            for rx, kw_tier, raw_pat in self.keyword_patterns:
                if rx.search(text_blob):
                    tier = self._elevate(tier, kw_tier, f"keyword:{raw_pat}", reasons)
                    facets.update(self.keyword_facets.get(raw_pat, ()))

        final_tier = tier if tier is not None else self.TIER_PERSONAL
        if not reasons:
            reasons.append(f"default={final_tier}")
        return {
            "tier": final_tier,
            "rank": self.TIER_RANK[final_tier],
            "facets": sorted(facets),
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
        allowed_facets: Optional[Iterable[str]] = None,
        audience: Optional[str] = None,
        stream: str = "",
        scope: str = "",
    ) -> Dict[str, Any]:
        """Partition events by tier and facets without mutating source dicts."""
        eff_aud: Optional[str] = None
        eff_facets = allowed_facets
        if audience is not None:
            preset = self.resolveAudience(audience)
            eff_aud = preset["audience"]
            max_tier = preset["max_tier"]
            if eff_facets is None:
                eff_facets = preset["allowed_facets"]
        eff_max = self.normalizeFilter(max_tier)
        allowed: List[Dict[str, Any]] = []
        redacted_by_stream: Dict[str, int] = {}
        tier_counts: Dict[str, int] = {t: 0 for t in self.TIERS}
        redacted_count = 0
        for ev in events:
            verdict = self.classify(ev, stream=stream, scope=scope)
            tier = verdict["tier"]
            tier_counts[tier] += 1
            if self.isAllowed(
                tier, eff_max, facets=verdict["facets"], allowed_facets=eff_facets
            ):
                allowed.append({"event": ev, "privacy": verdict})
            else:
                redacted_count += 1
                s_key = verdict["stream"] or "unknown"
                redacted_by_stream[s_key] = redacted_by_stream.get(s_key, 0) + 1
        return {
            "max_tier": eff_max,
            "audience": eff_aud,
            "allowed_facets": (
                None if eff_facets is None else sorted(self._normalizeFacets(eff_facets, strict=False))
            ),
            "allowed": allowed,
            "redacted_count": redacted_count,
            "redacted_by_stream": redacted_by_stream,
            "tier_counts": tier_counts,
        }

    def filterTurns(
        self,
        turns: Iterable[Mapping[str, Any]],
        *,
        max_tier: str = TIER_PERSONAL,
        allowed_facets: Optional[Iterable[str]] = None,
        audience: Optional[str] = None,
        stream: str = "gemini",
        scope: str = "",
    ) -> Dict[str, Any]:
        """Filter chat turns by tier/facets and compute upward taint rollup."""
        eff_aud: Optional[str] = None
        eff_facets = allowed_facets
        if audience is not None:
            preset = self.resolveAudience(audience)
            eff_aud = preset["audience"]
            max_tier = preset["max_tier"]
            if eff_facets is None:
                eff_facets = preset["allowed_facets"]
        eff_max = self.normalizeFilter(max_tier)
        allowed: List[Dict[str, Any]] = []
        redacted_count = 0
        tainted_tier = self.TIER_PUBLIC
        tainted_facets: Set[str] = set()
        for turn in turns:
            ev = self._turnEvent(turn, stream, scope)
            verdict = self.classify(ev, stream=stream, scope=scope)
            if self.tierRank(verdict["tier"]) > self.tierRank(tainted_tier):
                tainted_tier = verdict["tier"]
            tainted_facets.update(verdict["facets"])
            if self.isAllowed(
                verdict["tier"],
                eff_max,
                facets=verdict["facets"],
                allowed_facets=eff_facets,
            ):
                allowed.append({"turn": turn, "privacy": verdict})
            else:
                redacted_count += 1
        return {
            "max_tier": eff_max,
            "audience": eff_aud,
            "allowed": allowed,
            "redacted_count": redacted_count,
            "tainted_tier": tainted_tier,
            "tainted_facets": sorted(tainted_facets),
        }

    def classifyChat(
        self,
        chat: Mapping[str, Any],
        *,
        stream: str = "gemini",
        scope: str = "",
    ) -> Dict[str, Any]:
        """Classify a chat and propagate max turn tier and union facets upward."""
        eff_scope = str(scope or chat.get("scope") or chat.get("account") or "").strip()
        head_verdict = self.classify(chat, stream=stream, scope=eff_scope)
        top_tier = str(head_verdict["tier"])
        all_facets: Set[str] = set(head_verdict["facets"])
        reasons: List[str] = list(head_verdict["reasons"])
        turns = list(chat.get("turns") or ())
        tainted_turns = 0
        for idx, turn in enumerate(turns, start=1):
            if not isinstance(turn, Mapping):
                continue
            tv = self.classify(
                self._turnEvent(turn, stream, eff_scope),
                stream=stream,
                scope=eff_scope,
            )
            if self.tierRank(tv["tier"]) > self.tierRank(top_tier):
                top_tier = tv["tier"]
                reasons.append(f"turn:{idx}={top_tier}")
            if tv["facets"] or self.tierRank(tv["tier"]) >= self.tierRank(
                self.TIER_CONFIDENTIAL
            ):
                tainted_turns += 1
            all_facets.update(tv["facets"])
        return {
            "tier": top_tier,
            "rank": self.TIER_RANK[top_tier],
            "facets": sorted(all_facets),
            "reasons": reasons,
            "tainted_turn_count": tainted_turns,
            "turn_count": len(turns),
            "stream": str(stream or "gemini").strip().lower(),
            "scope": eff_scope,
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
