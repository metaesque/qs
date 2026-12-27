"""Quote-aware Bash command verb, pipeline, category, and significance classifier."""

from pathlib import PurePosixPath
import re
import shlex
from typing import Any, Dict, List, Sequence, Tuple


class CommandClassifier:
    """Extracts primary verb, subcommand, pipeline verbs, category, and score."""

    WRAPPERS = frozenset(
        {"sudo", "env", "time", "nice", "nohup", "timeout", "command", "builtin", "exec"}
    )
    WRAPPER_VALUE_FLAGS = frozenset({"-u", "-g", "-n", "-s", "-k", "-C"})
    SUBCOMMAND_VERBS = frozenset(
        {
            "git", "gh", "docker", "podman", "kubectl", "helm", "make",
            "npm", "npx", "pnpm", "yarn", "cargo", "go", "gcloud", "aws",
            "az", "brew", "tailscale", "systemctl", "launchctl", "uv",
            "pip", "pip3", "orb", "orbctl",
        }
    )
    HIGH_IMPACT_TOKENS = frozenset(
        {
            "rm", "kill", "killall", "pkill", "deploy", "push", "rebase",
            "reset", "merge", "apply", "migrate", "destroy", "prune", "chmod",
            "chown",
        }
    )
    LOW_SIGNAL_VERBS = frozenset(
        {"cd", "pwd", "ls", "ll", "la", "clear", "exit", "history", "dirs"}
    )
    ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
    REDIRECT_RE = re.compile(r"(?:^|[\s\w])(?:\d?>>?|<<?<?|&>)(?:\s|$|\S)")

    CATEGORY_GROUPS: Dict[str, Tuple[str, ...]] = {
        "vcs": ("git", "gh", "hg", "svn", "jj"),
        "build": (
            "make", "cmake", "cargo", "go", "gcc", "clang", "javac",
            "mvn", "gradle", "bazel", "ninja",
        ),
        "test": ("pytest", "unittest", "jest", "vitest", "mocha", "tox", "nox"),
        "python": (
            "python", "python3", "pip", "pip3", "uv", "poetry", "conda",
            "ruff", "mypy", "flake8", "black",
        ),
        "node": ("node", "npm", "npx", "pnpm", "yarn", "bun", "deno", "tsc"),
        "container": ("docker", "podman", "kubectl", "helm", "orb", "orbctl"),
        "remote": ("ssh", "scp", "rsync", "sftp", "mosh", "tailscale", "gcloud", "aws", "az"),
        "nav": ("cd", "pushd", "popd", "pwd", "dirs", "z"),
        "file": (
            "ls", "ll", "la", "cp", "mv", "rm", "mkdir", "rmdir", "touch",
            "chmod", "chown", "ln", "tar", "zip", "unzip", "gzip", "gunzip",
            "find", "fd", "tree", "cat", "head", "tail", "less", "more",
            "wc", "stat", "du", "df",
        ),
        "search": ("grep", "rg", "ag", "ack", "awk", "sed", "jq", "yq", "cut", "sort", "uniq", "tr", "diff"),
        "process": ("ps", "top", "htop", "kill", "pkill", "killall", "pgrep", "lsof", "launchctl", "systemctl", "jobs", "fg", "bg"),
        "net": ("curl", "wget", "ping", "dig", "nslookup", "nc", "netstat", "ss", "ip", "ifconfig", "http"),
        "editor": ("emacs", "emacsclient", "vim", "nvim", "vi", "nano", "code", "subl"),
        "system": ("brew", "apt", "apt-get", "yum", "dnf", "pacman", "uname", "whoami", "id", "env", "export", "alias", "history", "clear", "exit", "source"),
    }
    VERB_TO_CATEGORY: Dict[str, str] = {
        verb: cat for cat, verbs in CATEGORY_GROUPS.items() for verb in verbs
    }
    CATEGORY_BASE_SCORE: Dict[str, int] = {
        "nav": 25,
        "file": 35,
        "search": 45,
        "editor": 45,
        "system": 50,
        "process": 55,
        "net": 55,
        "python": 55,
        "node": 55,
        "vcs": 65,
        "build": 65,
        "test": 65,
        "container": 65,
        "remote": 65,
        "other": 40,
    }

    @classmethod
    def splitPipeline(cls, command: str) -> List[str]:
        """Split command into quote-aware pipeline and compound chain segments."""
        raw = str(command or "").replace("\\\r\n", " ").replace("\\\n", " ")
        segments: List[str] = []
        buf: List[str] = []
        in_single = False
        in_double = False
        escaped = False
        idx = 0
        n = len(raw)

        while idx < n:
            ch = raw[idx]
            if escaped:
                buf.append(ch)
                escaped = False
                idx += 1
                continue
            if ch == "\\" and not in_single:
                buf.append(ch)
                escaped = True
                idx += 1
                continue
            if ch == "'" and not in_double:
                in_single = not in_single
                buf.append(ch)
                idx += 1
                continue
            if ch == '"' and not in_single:
                in_double = not in_double
                buf.append(ch)
                idx += 1
                continue
            if not in_single and not in_double:
                two = raw[idx : idx + 2]
                if two in ("&&", "||", "|&"):
                    seg = "".join(buf).strip()
                    if seg:
                        segments.append(seg)
                    buf = []
                    idx += 2
                    continue
                if ch in ("|", ";", "\n"):
                    seg = "".join(buf).strip()
                    if seg:
                        segments.append(seg)
                    buf = []
                    idx += 1
                    continue
            buf.append(ch)
            idx += 1

        tail = "".join(buf).strip()
        if tail:
            segments.append(tail)
        return segments

    @classmethod
    def _tokenize(cls, segment: str) -> List[str]:
        """Tokenize one command segment tolerating unmatched quotes."""
        try:
            return shlex.split(segment, posix=True)
        except ValueError:
            return [tok for tok in segment.split() if tok]

    @classmethod
    def _normVerb(cls, raw_token: str) -> str:
        """Normalize a command token to its lowercase basename."""
        cleaned = str(raw_token or "").strip().strip("'\"")
        if not cleaned:
            return ""
        if "/" in cleaned:
            cleaned = PurePosixPath(cleaned).name
        return cleaned.lower()

    @classmethod
    def stripWrappers(
        cls, tokens: Sequence[str]
    ) -> Tuple[List[str], Dict[str, Any]]:
        """Strip leading env assignments and wrapper prefixes from tokens."""
        idx = 0
        n = len(tokens)
        env_vars: List[str] = []
        wrappers: List[str] = []
        is_sudo = False

        while idx < n:
            tok = str(tokens[idx])
            if cls.ENV_ASSIGN_RE.match(tok):
                env_vars.append(tok.split("=", 1)[0])
                idx += 1
                continue
            verb = cls._normVerb(tok)
            if verb not in cls.WRAPPERS:
                break
            wrappers.append(verb)
            if verb == "sudo":
                is_sudo = True
            idx += 1
            while idx < n and str(tokens[idx]).startswith("-"):
                flag = str(tokens[idx])
                idx += 1
                if flag in cls.WRAPPER_VALUE_FLAGS and idx < n:
                    idx += 1
            if verb == "timeout" and idx < n and re.match(r"^\d+(?:\.\d+)?[smhd]?$", str(tokens[idx])):
                idx += 1

        return list(tokens[idx:]), {
            "is_sudo": is_sudo,
            "wrappers": wrappers,
            "env_vars": env_vars,
        }

    @classmethod
    def extractVerbs(cls, command: str) -> List[str]:
        """Extract normalized top-level verbs across all pipeline segments."""
        verbs: List[str] = []
        for seg in cls.splitPipeline(command):
            if seg.startswith("#"):
                continue
            toks = cls._tokenize(seg)
            rest, meta = cls.stripWrappers(toks)
            if rest:
                verb = cls._normVerb(rest[0])
                if verb:
                    verbs.append(verb)
            elif meta["wrappers"]:
                verbs.append(meta["wrappers"][-1])
        return verbs

    @classmethod
    def _extractSubcommand(cls, verb: str, rest_tokens: Sequence[str]) -> str:
        """Extract first non-flag subcommand token for known multi-verb tools."""
        if verb not in cls.SUBCOMMAND_VERBS or len(rest_tokens) < 2:
            return ""
        for tok in rest_tokens[1:]:
            if not tok or tok.startswith("-"):
                continue
            if "/" in tok or "=" in tok or tok.startswith("$"):
                continue
            return tok.lower()[:24]
        return ""

    @classmethod
    def _scoreSignificance(
        cls,
        verb: str,
        subcmd: str,
        category: str,
        is_sudo: bool,
        pipeline_len: int,
        is_multiline: bool,
        has_redirect: bool,
    ) -> int:
        """Compute deterministic significance score clamped to 20..85."""
        if verb in cls.LOW_SIGNAL_VERBS and pipeline_len <= 1 and not is_sudo:
            return 20
        score = cls.CATEGORY_BASE_SCORE.get(category, 40)
        if is_sudo:
            score += 10
        if pipeline_len > 1:
            score += 5
        if is_multiline:
            score += 5
        if has_redirect:
            score += 5
        if verb in cls.HIGH_IMPACT_TOKENS or subcmd in cls.HIGH_IMPACT_TOKENS:
            score += 10
        return max(20, min(85, score))

    @classmethod
    def classify(cls, command: str) -> Dict[str, Any]:
        """Classify a Bash command into verb, subcommand, pipeline, category, and score."""
        raw = str(command or "").strip()
        if not raw:
            return {
                "primary_verb": "",
                "subcommand": "",
                "pipeline_verbs": [],
                "pipeline_len": 0,
                "category": "other",
                "is_sudo": False,
                "is_multiline": False,
                "has_pipe": False,
                "has_redirect": False,
                "wrappers": [],
                "env_vars": [],
                "significance": 20,
            }

        segments = [s for s in cls.splitPipeline(raw) if not s.startswith("#")]
        first_toks = cls._tokenize(segments[0]) if segments else []
        rest, meta = cls.stripWrappers(first_toks)
        primary = cls._normVerb(rest[0]) if rest else (meta["wrappers"][-1] if meta["wrappers"] else "")
        subcmd = cls._extractSubcommand(primary, rest)
        verbs = cls.extractVerbs(raw)
        category = cls.VERB_TO_CATEGORY.get(primary, "other")
        if primary in ("python", "python3") and any("unittest" in t or "pytest" in t for t in rest[1:]):
            category = "test"
        is_multiline = "\n" in raw
        has_pipe = len(segments) > 1
        has_redirect = bool(cls.REDIRECT_RE.search(raw))
        sig = cls._scoreSignificance(
            primary,
            subcmd,
            category,
            bool(meta["is_sudo"]),
            len(segments),
            is_multiline,
            has_redirect,
        )
        return {
            "primary_verb": primary,
            "subcommand": subcmd,
            "pipeline_verbs": verbs,
            "pipeline_len": len(segments),
            "category": category,
            "is_sudo": bool(meta["is_sudo"]),
            "is_multiline": is_multiline,
            "has_pipe": has_pipe,
            "has_redirect": has_redirect,
            "wrappers": list(meta["wrappers"]),
            "env_vars": list(meta["env_vars"]),
            "significance": sig,
        }
