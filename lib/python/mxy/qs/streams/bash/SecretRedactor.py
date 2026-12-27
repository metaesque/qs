"""Deterministic pre-persistence secret scrubber for Bash command history."""

import re
from typing import Any, Dict, List, Mapping, Set, Tuple


class SecretRedactor:
    """Scrubs inline API keys, tokens, passwords, and secret env assignments."""

    REDACTED_PREFIX = "[REDACTED:"

    _URL_CRED_RE = re.compile(
        r"(?i)\b((?:https?|ftp|postgres(?:ql)?|mysql|redis|mongodb(?:\+srv)?|"
        r"amqp|ssh)://)([^/\s:@'\"]+):([^/\s@'\"]+)@"
    )
    _AUTH_HEADER_RE = re.compile(
        r"(?i)\b(Authorization\s*:\s*)(Bearer|Basic|Token)\s+([^\s'\"\\;]+)"
    )
    _BEARER_INLINE_RE = re.compile(
        r"(?i)\b(Bearer\s+)([A-Za-z0-9._~+/=-]{16,})"
    )
    _API_KEY_RE = re.compile(
        r"\b("
        r"sk-proj-[A-Za-z0-9_-]{16,}"
        r"|sk-ant-[A-Za-z0-9_-]{16,}"
        r"|sk-[A-Za-z0-9]{20,}"
        r"|AIza[0-9A-Za-z_-]{20,}"
        r"|ghp_[A-Za-z0-9]{20,}"
        r"|gho_[A-Za-z0-9]{20,}"
        r"|github_pat_[A-Za-z0-9_]{20,}"
        r"|xox[baprs]-[A-Za-z0-9-]{10,}"
        r"|AKIA[0-9A-Z]{16}"
        r"|glpat-[A-Za-z0-9_-]{16,}"
        r"|hf_[A-Za-z0-9]{16,}"
        r")\b"
    )
    _CURL_USER_RE = re.compile(
        r"(?i)(\bcurl\b[^\n;|&]*?\s(?:-u|--user)(?:=|\s+))"
        r"([^\s:'\"\\]+):([^\s'\"\\]+)"
    )
    _ENV_SECRET_RE = re.compile(
        r"(?i)(?<![A-Za-z0-9_-])([A-Z0-9_]*(?:API_KEY|SECRET|TOKEN|PASSWORD|"
        r"PASSWD|PRIVATE_KEY|ACCESS_KEY|AUTH_KEY|CLIENT_SECRET|CREDENTIALS)"
        r"[A-Z0-9_]*)(=)(?:\"([^\"\n]*)\"|'([^'\n]*)'|([^\s;|&'\"\\]+))"
    )
    _CLI_FLAG_RE = re.compile(
        r"(?i)((?:--(?:password|passwd|pass|token|api-key|apikey|secret|"
        r"auth-token|access-token|client-secret))(?:=|\s+))"
        r"(?:\"([^\"\n]*)\"|'([^'\n]*)'|([^\s;|&'\"\\]+))"
    )
    _SENSITIVE_KEY_RE = re.compile(
        r"(?i)(?:API_KEY|SECRET|TOKEN|PASSWORD|PASSWD|PRIVATE_KEY|"
        r"ACCESS_KEY|AUTH_KEY|CLIENT_SECRET|CREDENTIALS)"
    )

    @classmethod
    def _isPlaceholderOrVar(cls, raw_val: str) -> bool:
        """Return True when raw_val is empty, a shell var ref, or redacted."""
        val = str(raw_val or "").strip()
        if not val:
            return True
        if val.startswith(cls.REDACTED_PREFIX):
            return True
        if val.startswith("$"):
            return True
        return False

    @classmethod
    def _scrubUrlCreds(
        cls, text: str, cats: Set[str]
    ) -> Tuple[str, int]:
        """Scrub embedded user:password@ credentials in URLs."""
        count = 0

        def _repl(match: re.Match[str]) -> str:
            nonlocal count
            pwd = match.group(3)
            if cls._isPlaceholderOrVar(pwd):
                return match.group(0)
            count += 1
            cats.add("url_cred")
            return f"{match.group(1)}{match.group(2)}:[REDACTED:url_cred]@"

        return cls._URL_CRED_RE.sub(_repl, text), count

    @classmethod
    def _scrubAuthHeaders(
        cls, text: str, cats: Set[str]
    ) -> Tuple[str, int]:
        """Scrub Authorization Bearer/Basic/Token headers and inline Bearer."""
        count = 0

        def _replHeader(match: re.Match[str]) -> str:
            nonlocal count
            tok = match.group(3)
            if cls._isPlaceholderOrVar(tok):
                return match.group(0)
            count += 1
            cats.add("auth_token")
            return f"{match.group(1)}{match.group(2)} [REDACTED:auth_token]"

        out = cls._AUTH_HEADER_RE.sub(_replHeader, text)

        def _replBearer(match: re.Match[str]) -> str:
            nonlocal count
            tok = match.group(2)
            if cls._isPlaceholderOrVar(tok):
                return match.group(0)
            count += 1
            cats.add("bearer_token")
            return f"{match.group(1)}[REDACTED:bearer_token]"

        out = cls._BEARER_INLINE_RE.sub(_replBearer, out)
        return out, count

    @classmethod
    def _scrubApiKeys(
        cls, text: str, cats: Set[str]
    ) -> Tuple[str, int]:
        """Scrub well-known provider API keys and personal access tokens."""
        count = 0

        def _repl(match: re.Match[str]) -> str:
            nonlocal count
            count += 1
            cats.add("api_key")
            return "[REDACTED:api_key]"

        return cls._API_KEY_RE.sub(_repl, text), count

    @classmethod
    def _scrubQuotedPair(
        cls,
        prefix: str,
        dval: Any,
        sval: Any,
        uval: Any,
        tag: str,
    ) -> Tuple[str, bool]:
        """Replace a quoted or unquoted secret value preserving quote style."""
        if dval is not None:
            if cls._isPlaceholderOrVar(dval):
                return f'{prefix}"{dval}"', False
            return f'{prefix}"[REDACTED:{tag}]"', True
        if sval is not None:
            if cls._isPlaceholderOrVar(sval):
                return f"{prefix}'{sval}'", False
            return f"{prefix}'[REDACTED:{tag}]'", True
        raw_u = str(uval or "")
        if cls._isPlaceholderOrVar(raw_u):
            return f"{prefix}{raw_u}", False
        return f"{prefix}[REDACTED:{tag}]", True

    @classmethod
    def _scrubEnvAndCli(
        cls, text: str, cats: Set[str]
    ) -> Tuple[str, int]:
        """Scrub curl -u user:pass, CLI secret flags, and secret env vars."""
        count = 0

        def _replCurl(match: re.Match[str]) -> str:
            nonlocal count
            pwd = match.group(3)
            if cls._isPlaceholderOrVar(pwd):
                return match.group(0)
            count += 1
            cats.add("cli_secret")
            return f"{match.group(1)}{match.group(2)}:[REDACTED:cli_secret]"

        out = cls._CURL_USER_RE.sub(_replCurl, text)

        def _replCli(match: re.Match[str]) -> str:
            nonlocal count
            rewritten, changed = cls._scrubQuotedPair(
                match.group(1),
                match.group(2),
                match.group(3),
                match.group(4),
                "cli_secret",
            )
            if changed:
                count += 1
                cats.add("cli_secret")
            return rewritten

        out = cls._CLI_FLAG_RE.sub(_replCli, out)

        def _replEnv(match: re.Match[str]) -> str:
            nonlocal count
            prefix = f"{match.group(1)}{match.group(2)}"
            rewritten, changed = cls._scrubQuotedPair(
                prefix,
                match.group(3),
                match.group(4),
                match.group(5),
                "env_secret",
            )
            if changed:
                count += 1
                cats.add("env_secret")
            return rewritten

        out = cls._ENV_SECRET_RE.sub(_replEnv, out)
        return out, count

    @classmethod
    def redact(cls, text: str) -> Dict[str, Any]:
        """Scrub inline secrets from text and return redacted text plus stats."""
        raw = str(text or "")
        if not raw:
            return {"text": "", "redacted_count": 0, "categories": []}
        cats: Set[str] = set()
        total = 0
        cur, c1 = cls._scrubUrlCreds(raw, cats)
        total += c1
        cur, c2 = cls._scrubAuthHeaders(cur, cats)
        total += c2
        cur, c3 = cls._scrubApiKeys(cur, cats)
        total += c3
        cur, c4 = cls._scrubEnvAndCli(cur, cats)
        total += c4
        return {
            "text": cur,
            "redacted_count": total,
            "categories": sorted(cats),
        }

    @classmethod
    def redactText(cls, text: str) -> str:
        """Return deterministically redacted command text."""
        return str(cls.redact(text)["text"])

    @classmethod
    def hasSecrets(cls, text: str) -> bool:
        """Return True when text contains at least one scrubbable secret."""
        return int(cls.redact(text)["redacted_count"]) > 0

    @classmethod
    def redactEnvMap(cls, env_map: Mapping[str, Any]) -> Dict[str, str]:
        """Return a copy of env_map with sensitive keys or values redacted."""
        cleaned: Dict[str, str] = {}
        for raw_k, raw_v in env_map.items():
            key = str(raw_k)
            val = str(raw_v or "")
            if cls._SENSITIVE_KEY_RE.search(key) and not cls._isPlaceholderOrVar(val):
                cleaned[key] = "[REDACTED:env_secret]"
            else:
                cleaned[key] = cls.redactText(val)
        return cleaned
