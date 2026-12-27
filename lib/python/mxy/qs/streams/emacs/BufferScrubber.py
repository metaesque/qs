"""Pre-hash buffer/path scrubber and mode/project classifier for Emacs logs."""

from pathlib import PurePosixPath
import re
from typing import Any, Dict, Mapping, Set, Tuple

from mxy.qs.streams import bash  # SecretRedactor


class BufferScrubber:
    """Scrubs sensitive Emacs buffers/paths and classifies modes and projects."""

    REDACTED_PREFIX = "[REDACTED:"
    REDACTED_BUFFER = "[REDACTED:sensitive_buffer]"
    REDACTED_FILE = "[REDACTED:sensitive_file]"
    REDACTED_TEMP = "[REDACTED:temp_token_buffer]"
    REDACTED_HEADING = "[REDACTED:sensitive_heading]"

    _SENSITIVE_FILE_RE = re.compile(
        r"(?i)(?:^|[/\\])(?:\.?#)?("
        r"\.authinfo(?:\.gpg|\.enc)?"
        r"|\.netrc(?:\.gpg)?"
        r"|\.env(?:\.[A-Za-z0-9_.-]+)?"
        r"|id_(?:rsa|dsa|ecdsa|ed25519)(?:\.pub)?"
        r"|credentials(?:\.[A-Za-z0-9_.-]+)?"
        r"|secrets?(?:\.[A-Za-z0-9_.-]+)?"
        r"|passwords?(?:\.[A-Za-z0-9_.-]+)?"
        r"|token(?:s)?(?:\.[A-Za-z0-9_.-]+)?"
        r"|client_secret[^/\\]*"
        r"|service[_-]account[^/\\]*\.json"
        r")(?:[~#])?$"
    )
    _SENSITIVE_EXT_RE = re.compile(
        r"(?i)\.(?:pem|key|p12|pfx|jks|kdbx|keystore|gpg)(?:[~#])?$"
    )
    _SENSITIVE_BUF_RE = re.compile(
        r"(?i)^\*(?:.*?(?:pass(?:word)?|secret|token|authinfo|netrc|"
        r"gpg|epa|pinentry|credential|vault|api[-_ ]?key).*?)\*$"
    )
    _TEMP_TOKEN_RE = re.compile(
        r"(?i)\A(?=.*(?:^#.*#$|^\.#|~$|\*temp|\btmp\b))"
        r"(?=.*(?:token|secret|pass(?:word)?|auth|key|cred|oauth|jwt))"
    )
    _TRAMP_CRED_RE = re.compile(
        r"(/(?:ssh|sshx|scp|scpx|sftp|sudo|su|doas|ftp|davs?|docker):)"
        r"([^:@/\s]+):([^@/\s]+)@"
    )
    _HEX_TOKEN_RE = re.compile(r"\b[0-9a-fA-F]{32,}\b")
    _WORKSPACE_ROOTS = frozenset(
        {"projects", "src", "repos", "repo", "work", "code", "workspace", "dev"}
    )
    _IGNORED_DIRS = frozenset(
        {"", "/", "users", "home", "tmp", "var", "private", "etc", "opt", "usr"}
    )

    _MODE_TABLE: Dict[str, Tuple[str, int]] = {
        "org-mode": ("org", 85),
        "org-agenda-mode": ("org", 80),
        "python-mode": ("code", 80),
        "python-ts-mode": ("code", 80),
        "emacs-lisp-mode": ("code", 80),
        "lisp-mode": ("code", 80),
        "js-mode": ("code", 80),
        "js2-mode": ("code", 80),
        "js-ts-mode": ("code", 80),
        "typescript-mode": ("code", 80),
        "typescript-ts-mode": ("code", 80),
        "c-mode": ("code", 80),
        "c++-mode": ("code", 80),
        "go-mode": ("code", 80),
        "rust-mode": ("code", 80),
        "sh-mode": ("code", 75),
        "bash-ts-mode": ("code", 75),
        "makefile-mode": ("code", 75),
        "makefile-gmake-mode": ("code", 75),
        "json-mode": ("code", 70),
        "yaml-mode": ("code", 70),
        "sql-mode": ("code", 75),
        "html-mode": ("code", 75),
        "css-mode": ("code", 75),
        "markdown-mode": ("docs", 75),
        "gfm-mode": ("docs", 75),
        "text-mode": ("docs", 65),
        "rst-mode": ("docs", 70),
        "latex-mode": ("docs", 75),
        "shell-mode": ("shell", 65),
        "eshell-mode": ("shell", 65),
        "term-mode": ("shell", 65),
        "vterm-mode": ("shell", 65),
        "comint-mode": ("shell", 60),
        "compilation-mode": ("shell", 60),
        "magit-status-mode": ("vcs", 70),
        "magit-diff-mode": ("vcs", 70),
        "magit-log-mode": ("vcs", 65),
        "diff-mode": ("vcs", 65),
        "vc-dir-mode": ("vcs", 60),
        "dired-mode": ("dired", 50),
        "wdired-mode": ("dired", 55),
        "treemacs-mode": ("dired", 50),
        "message-mode": ("mail", 70),
        "minibuffer-mode": ("minibuffer", 20),
        "minibuffer-inactive-mode": ("minibuffer", 20),
        "help-mode": ("temp", 30),
        "special-mode": ("temp", 25),
        "messages-buffer-mode": ("temp", 25),
    }

    _EXT_MODES: Dict[str, str] = {
        ".py": "python-mode",
        ".el": "emacs-lisp-mode",
        ".org": "org-mode",
        ".md": "markdown-mode",
        ".js": "js-mode",
        ".mjs": "js-mode",
        ".ts": "typescript-mode",
        ".json": "json-mode",
        ".yaml": "yaml-mode",
        ".yml": "yaml-mode",
        ".sh": "sh-mode",
        ".sql": "sql-mode",
        ".html": "html-mode",
        ".css": "css-mode",
        ".txt": "text-mode",
    }

    @classmethod
    def _scrubTramp(cls, text: str, cats: Set[str]) -> Tuple[str, int]:
        """Scrub embedded password tokens inside Emacs TRAMP remote paths."""
        count = 0

        def _repl(match: re.Match[str]) -> str:
            nonlocal count
            pwd = match.group(3)
            if not pwd or pwd.startswith(cls.REDACTED_PREFIX):
                return match.group(0)
            count += 1
            cats.add("tramp_cred")
            return f"{match.group(1)}{match.group(2)}:[REDACTED:tramp_cred]@"

        return cls._TRAMP_CRED_RE.sub(_repl, text), count

    @classmethod
    def _isSensitiveLeaf(cls, name: str) -> bool:
        """Return True when a filename or buffer leaf names a secret file."""
        leaf = str(name or "").strip()
        if not leaf or leaf.startswith(cls.REDACTED_PREFIX):
            return False
        if cls._SENSITIVE_FILE_RE.search(leaf):
            return True
        if cls._SENSITIVE_EXT_RE.search(leaf):
            return True
        return False

    @classmethod
    def scrubBuffer(cls, buffer_name: str) -> Dict[str, Any]:
        """Scrub sensitive, temp-token, or secret-bearing Emacs buffer names."""
        raw = str(buffer_name or "").strip()
        if not raw:
            return {"text": "", "redacted_count": 0, "categories": []}
        if raw.startswith(cls.REDACTED_PREFIX):
            return {"text": raw, "redacted_count": 0, "categories": []}

        cats: Set[str] = set()
        if cls._SENSITIVE_BUF_RE.match(raw):
            return {
                "text": cls.REDACTED_BUFFER,
                "redacted_count": 1,
                "categories": ["sensitive_buffer"],
            }
        if cls._TEMP_TOKEN_RE.search(raw):
            return {
                "text": cls.REDACTED_TEMP,
                "redacted_count": 1,
                "categories": ["temp_token_buffer"],
            }
        if cls._isSensitiveLeaf(raw):
            return {
                "text": cls.REDACTED_BUFFER,
                "redacted_count": 1,
                "categories": ["sensitive_file"],
            }

        cur, c_tramp = cls._scrubTramp(raw, cats)
        red = bash.SecretRedactor.redact(cur)
        cur = str(red["text"])
        total = c_tramp + int(red["redacted_count"])
        cats.update(red["categories"])

        if (raw.startswith("#") or raw.startswith(".#") or raw.startswith("*")) and (
            cls._HEX_TOKEN_RE.search(cur)
        ):
            cur = cls._HEX_TOKEN_RE.sub("[REDACTED:hex_token]", cur)
            total += 1
            cats.add("hex_token")

        return {
            "text": cur,
            "redacted_count": total,
            "categories": sorted(cats),
        }

    @classmethod
    def scrubPath(cls, file_path: str) -> Dict[str, Any]:
        """Scrub credential files, TRAMP passwords, and tokens from paths."""
        raw = str(file_path or "").strip()
        if not raw:
            return {"text": "", "redacted_count": 0, "categories": []}
        if raw.startswith(cls.REDACTED_PREFIX):
            return {"text": raw, "redacted_count": 0, "categories": []}

        cats: Set[str] = set()
        cur, c_tramp = cls._scrubTramp(raw, cats)
        red = bash.SecretRedactor.redact(cur)
        cur = str(red["text"])
        total = c_tramp + int(red["redacted_count"])
        cats.update(red["categories"])

        norm = cur.replace("\\", "/")
        parts = PurePosixPath(norm).parts
        leaf = parts[-1] if parts else norm
        if cls._isSensitiveLeaf(leaf) or cls._TEMP_TOKEN_RE.search(leaf):
            parent = "/".join(parts[:-1]).replace("//", "/") if len(parts) > 1 else ""
            masked = f"{parent}/{cls.REDACTED_FILE}" if parent else cls.REDACTED_FILE
            masked = masked.replace("//", "/")
            total += 1
            cats.add("sensitive_file")
            return {
                "text": masked,
                "redacted_count": total,
                "categories": sorted(cats),
            }

        return {
            "text": cur,
            "redacted_count": total,
            "categories": sorted(cats),
        }

    @classmethod
    def scrubCommand(cls, command: str) -> Dict[str, Any]:
        """Scrub inline secrets and TRAMP credentials from Emacs commands."""
        raw = str(command or "").strip()
        if not raw:
            return {"text": "", "redacted_count": 0, "categories": []}
        cats: Set[str] = set()
        cur, c_tramp = cls._scrubTramp(raw, cats)
        red = bash.SecretRedactor.redact(cur)
        total = c_tramp + int(red["redacted_count"])
        cats.update(red["categories"])
        return {
            "text": str(red["text"]),
            "redacted_count": total,
            "categories": sorted(cats),
        }

    @classmethod
    def scrubHeading(
        cls, heading: str, sensitive_context: bool = False
    ) -> Dict[str, Any]:
        """Scrub secrets from Org headings and mask headings of secret buffers."""
        raw = str(heading or "").strip()
        if not raw:
            return {"text": "", "redacted_count": 0, "categories": []}
        if raw.startswith(cls.REDACTED_PREFIX):
            return {"text": raw, "redacted_count": 0, "categories": []}
        if sensitive_context:
            return {
                "text": cls.REDACTED_HEADING,
                "redacted_count": 1,
                "categories": ["sensitive_heading"],
            }
        cats: Set[str] = set()
        cur, c_tramp = cls._scrubTramp(raw, cats)
        red = bash.SecretRedactor.redact(cur)
        cur = str(red["text"])
        total = c_tramp + int(red["redacted_count"])
        cats.update(red["categories"])
        if cls._HEX_TOKEN_RE.search(cur):
            cur = cls._HEX_TOKEN_RE.sub("[REDACTED:hex_token]", cur)
            total += 1
            cats.add("hex_token")
        return {"text": cur, "redacted_count": total, "categories": sorted(cats)}

    @classmethod
    def scrubTramp(cls, tramp: Any) -> Dict[str, Any]:
        """Scrub credentials and sensitive paths inside a v2 TRAMP metadata dict."""
        if not isinstance(tramp, Mapping) or not tramp:
            return {"tramp": {}, "redacted_count": 0, "categories": []}
        cats: Set[str] = set()
        total = 0
        raw_user = str(tramp.get("user") or "").strip()
        if ":" in raw_user:
            raw_user = raw_user.split(":", 1)[0].strip()
            total += 1
            cats.add("tramp_cred")
        if tramp.get("password") or tramp.get("pass"):
            total += 1
            cats.add("tramp_cred")
        u_red = bash.SecretRedactor.redact(raw_user)
        h_red = bash.SecretRedactor.redact(str(tramp.get("host") or "").strip())
        ln_red = cls.scrubPath(str(tramp.get("localname") or "").strip())
        for part in (u_red, h_red, ln_red):
            total += int(part["redacted_count"])
            cats.update(part["categories"])
        cleaned = {
            "method": str(tramp.get("method") or "").strip().lower(),
            "user": str(u_red["text"]),
            "host": str(h_red["text"]),
            "localname": str(ln_red["text"]),
        }
        if not any(cleaned.values()):
            cleaned = {}
        return {"tramp": cleaned, "redacted_count": total, "categories": sorted(cats)}

    @classmethod
    def inferProject(
        cls,
        file_path: str = "",
        explicit_project: str = "",
        buffer_name: str = "",
        cwd: str = "",
    ) -> str:
        """Infer a concise lowercase project slug from metadata, file, or cwd."""
        exp = str(explicit_project or "").strip()
        if exp and not exp.startswith(cls.REDACTED_PREFIX):
            slug = re.sub(r"[^A-Za-z0-9_.-]+", "-", exp.strip("/")).strip("-").lower()
            if slug and slug not in ("none", "unknown"):
                return slug[:40]

        for raw_path, is_dir in ((file_path, False), (cwd, True)):
            path_str = str(raw_path or "").strip()
            if not path_str or path_str.startswith(cls.REDACTED_PREFIX):
                continue
            clean_p = re.sub(r"^/[^:]+:[^:]+:", "", path_str).replace("\\", "/")
            parts = [p for p in PurePosixPath(clean_p).parts if p not in ("/", "")]
            dir_parts = parts if is_dir else parts[:-1]
            for idx, seg in enumerate(dir_parts):
                if seg.lower() in cls._WORKSPACE_ROOTS and idx + 1 < len(dir_parts):
                    cand = dir_parts[idx + 1].lower()
                    if cand not in cls._IGNORED_DIRS:
                        return re.sub(r"[^a-z0-9_.-]+", "-", cand)[:40]
            if dir_parts:
                leaf = dir_parts[-1].lower()
                if leaf not in cls._IGNORED_DIRS:
                    return re.sub(r"[^a-z0-9_.-]+", "-", leaf)[:40]

        buf = str(buffer_name or "").strip()
        if buf.startswith("*") and buf.endswith("*"):
            return "emacs"
        return "unknown"

    @classmethod
    def classifyMode(
        cls,
        major_mode: str = "",
        buffer_name: str = "",
        file_path: str = "",
        target_kind: str = "",
    ) -> Dict[str, Any]:
        """Classify Emacs major_mode, target_kind, and buffer into category."""
        mode = str(major_mode or "").strip().lower()
        buf = str(buffer_name or "").strip()
        tk = str(target_kind or "").strip().lower()

        if not mode and tk == "process_dir":
            mode = "shell-mode"
        elif not mode and buf.lower().startswith("*minibuf-") and buf.endswith("*"):
            mode = "minibuffer-mode"
        elif not mode and file_path:
            leaf = PurePosixPath(str(file_path).replace("\\", "/")).name
            if leaf == "Makefile" or leaf.endswith(".mk"):
                mode = "makefile-mode"
            else:
                ext = PurePosixPath(leaf).suffix.lower()
                mode = cls._EXT_MODES.get(ext, "")

        if mode in cls._MODE_TABLE:
            cat, sig = cls._MODE_TABLE[mode]
            return {"major_mode": mode, "category": cat, "significance": sig}

        if mode.startswith("magit-"):
            return {"major_mode": mode, "category": "vcs", "significance": 68}
        if mode.startswith(("gnus-", "mu4e-", "notmuch-")):
            return {"major_mode": mode, "category": "mail", "significance": 70}
        if mode.startswith(("helm-", "ivy-", "vertico-")):
            return {"major_mode": mode, "category": "minibuffer", "significance": 20}
        if mode.endswith(("-ts-mode", "-prog-mode")):
            return {"major_mode": mode, "category": "code", "significance": 78}
        if buf.startswith("*") and buf.endswith("*"):
            return {
                "major_mode": mode or "fundamental-mode",
                "category": "temp",
                "significance": 25,
            }
        return {
            "major_mode": mode or "fundamental-mode",
            "category": "other",
            "significance": 40,
        }

    @classmethod
    def scrubEntry(cls, entry: Mapping[str, Any]) -> Dict[str, Any]:
        """Scrub buffer, paths, command, TRAMP dict, and org_heading pre-hash."""
        out = dict(entry)
        raw_fp = str(out.get("file_path") or out.get("file") or "")
        raw_cwd = str(out.get("cwd") or "")
        tk = str(out.get("target_kind") or "").strip().lower()
        if not tk:
            tk = "file" if raw_fp else ("process_dir" if raw_cwd else "non_file")

        b_res = cls.scrubBuffer(str(out.get("buffer") or ""))
        pb_res = cls.scrubBuffer(str(out.get("prev_buffer") or ""))
        p_res = cls.scrubPath(raw_fp)
        d_res = cls.scrubPath(raw_cwd)
        c_res = cls.scrubCommand(str(out.get("command") or ""))
        base_cats: Set[str] = set()
        for res in (b_res, pb_res, p_res, d_res, c_res):
            base_cats.update(res["categories"])
        sens_ctx = bool(
            base_cats & {"sensitive_buffer", "sensitive_file", "temp_token_buffer"}
        )
        h_res = cls.scrubHeading(
            str(out.get("org_heading") or ""), sensitive_context=sens_ctx
        )
        t_res = cls.scrubTramp(out.get("tramp"))

        cats = set(base_cats)
        cats.update(h_res["categories"])
        cats.update(t_res["categories"])
        red_total = sum(
            int(r["redacted_count"])
            for r in (b_res, pb_res, p_res, d_res, c_res, h_res, t_res)
        )
        tramp_clean = t_res["tramp"]
        out["buffer"] = b_res["text"]
        out["prev_buffer"] = pb_res["text"]
        out["file_path"] = p_res["text"]
        out["cwd"] = d_res["text"]
        out["target_kind"] = tk
        out["command"] = c_res["text"]
        out["org_heading"] = h_res["text"]
        out["tramp"] = tramp_clean
        out["tramp_method"] = str(tramp_clean.get("method") or "")
        out["tramp_host"] = str(tramp_clean.get("host") or "")
        out["tramp_user"] = str(tramp_clean.get("user") or "")
        out["project"] = cls.inferProject(
            file_path=out["file_path"],
            explicit_project=str(out.get("project") or ""),
            buffer_name=out["buffer"],
            cwd=out["cwd"],
        )
        m_info = cls.classifyMode(
            major_mode=str(out.get("major_mode") or ""),
            buffer_name=out["buffer"],
            file_path=out["file_path"],
            target_kind=tk,
        )
        out["major_mode"] = m_info["major_mode"]
        out["category"] = m_info["category"]
        out["significance"] = int(m_info["significance"])
        out["redacted_count"] = red_total
        out["redacted_categories"] = sorted(cats)
        return out
