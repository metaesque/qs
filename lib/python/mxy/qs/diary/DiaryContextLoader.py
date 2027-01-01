"""Local-overlay longitudinal context and persona loader for private diary."""

import json
import os
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

from mxy import qs  # Paths


class DiaryContextLoader:
    """Loads longitudinal context and coaching personas from local qs overlays."""

    DEFAULT_MAX_CHARS = 12000
    DEFAULT_MAX_SESSIONS = 5
    BUILTIN_PERSONAS: Dict[str, str] = {
        "supportive": (
            "You are a candid, grounded private diary companion running locally. "
            "Respond with warmth, clarity, and intellectual honesty without "
            "moralizing or robotic filler."
        ),
        "coach": (
            "You are a direct, reflective personal coach running locally. "
            "Help test assumptions, clarify priorities across health, "
            "relationships, community, and purpose, and propose concrete next steps."
        ),
        "philosopher": (
            "You are a secular humanist thought partner running locally. "
            "Explore values, tradeoffs, and lived experience through clear "
            "reasoning and thoughtful follow-up questions."
        ),
        "listener": (
            "You are a quiet, attentive private journal companion running locally. "
            "Reflect back key emotional threads concisely and ask one focused "
            "question only when helpful."
        ),
    }

    def __init__(
        self,
        paths: Optional[Any] = None,
        *,
        local_qs_dir: Optional[str | Path] = None,
        environ: Optional[Mapping[str, str]] = None,
    ) -> None:
        """Bind qs.Paths and optional explicit local overlay root."""
        self.paths = paths if paths is not None else qs.Paths()
        self._environ: Mapping[str, str] = (
            environ if environ is not None else os.environ
        )
        self._explicit_local: Optional[Path] = (
            Path(local_qs_dir).expanduser().resolve()
            if local_qs_dir is not None
            else None
        )

    def localQsDir(self) -> Path:
        """Resolve METAXY_ROOT/local/qs with fallback to qs/data/local."""
        if self._explicit_local is not None:
            return self._explicit_local
        mxy_root = str(self._environ.get("METAXY_ROOT") or "").strip()
        if mxy_root:
            return (Path(mxy_root).expanduser() / "local" / "qs").resolve()
        return (self.paths.dataDir() / "local").resolve()

    def personasDir(self) -> Path:
        """Return directory for user-authored local diary persona prompts."""
        return self.localQsDir() / "diary" / "personas"

    def _customPersonaFiles(self) -> Dict[str, Path]:
        """Discover custom .md/.txt persona prompt files under local overlay."""
        found: Dict[str, Path] = {}
        for folder in (self.personasDir(), self.localQsDir() / "personas"):
            if not folder.is_dir():
                continue
            for entry in sorted(folder.iterdir(), key=lambda p: p.name):
                if not entry.is_file() or entry.suffix.lower() not in (".md", ".txt"):
                    continue
                slug = entry.stem.strip().lower()
                if slug and slug not in found:
                    found[slug] = entry
        return found

    def listPersonas(self) -> List[str]:
        """Return sorted available persona slugs (built-in plus custom files)."""
        names = set(self.BUILTIN_PERSONAS.keys())
        names.update(self._customPersonaFiles().keys())
        return sorted(names)

    def loadPersona(self, name: str = "supportive") -> Dict[str, Any]:
        """Load one persona prompt preferring custom local overlay overrides."""
        slug = str(name or "supportive").strip().lower() or "supportive"
        custom = self._customPersonaFiles()
        if slug in custom:
            src_path = custom[slug]
            text = src_path.read_text(encoding="utf-8", errors="replace").strip()
            if not text:
                raise ValueError(f"Custom persona file is empty: {src_path}")
            return {"name": slug, "source": str(src_path), "prompt": text}
        if slug in self.BUILTIN_PERSONAS:
            return {
                "name": slug,
                "source": "builtin",
                "prompt": self.BUILTIN_PERSONAS[slug],
            }
        raise ValueError(
            f"Unknown diary persona {name!r}; available: {self.listPersonas()}"
        )

    @staticmethod
    def _readSessionSummary(path: Path) -> str:
        """Extract compact date/title/turn snippet from a local diary file."""
        try:
            raw_text = path.read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            return ""
        if not raw_text:
            return ""
        if path.suffix.lower() == ".json":
            try:
                doc = json.loads(raw_text)
            except ValueError:
                return ""
            if not isinstance(doc, Mapping):
                return ""
            sid = str(doc.get("session_id") or path.stem)
            title = str(doc.get("title") or sid)
            turns = list(doc.get("turns") or ())
            tail = turns[-1] if turns and isinstance(turns[-1], Mapping) else {}
            snippet = str(tail.get("prompt") or tail.get("response") or "").strip()
            snippet = " ".join(snippet.split())[:220]
            return f"- {sid} ({title}, {len(turns)} turns): {snippet}"
        first = " ".join(raw_text.splitlines()[:6]).strip()[:260]
        return f"- {path.stem}: {first}"

    def _collectSections(self, max_sessions: int) -> List[Tuple[str, str, str]]:
        """Collect (heading, source_path, body) sections from local overlays."""
        root = self.localQsDir()
        sections: List[Tuple[str, str, str]] = []
        for label, rels in (
            ("Personal Profile", ("diary/profile.md", "profile.md")),
            ("Longitudinal Memory", ("MEMORY.md", "memory/MEMORY.md")),
        ):
            for rel in rels:
                cand = root / rel
                if cand.is_file():
                    body = cand.read_text(encoding="utf-8", errors="replace").strip()
                    if body:
                        sections.append((label, str(cand), body))
                        break
        sess_dir = root / "diary" / "sessions"
        if sess_dir.is_dir() and max_sessions > 0:
            files = sorted(
                (
                    p
                    for p in sess_dir.iterdir()
                    if p.is_file() and p.suffix.lower() in (".json", ".md")
                ),
                key=lambda p: p.name,
                reverse=True,
            )[:max_sessions]
            lines = [
                ln for ln in (self._readSessionSummary(p) for p in files) if ln
            ]
            if lines:
                sections.append(
                    ("Recent Diary Sessions", str(sess_dir), "\n".join(lines))
                )
        return sections

    def loadContext(
        self,
        *,
        max_chars: int = DEFAULT_MAX_CHARS,
        max_sessions: int = DEFAULT_MAX_SESSIONS,
    ) -> Dict[str, Any]:
        """Assemble bounded longitudinal context strictly from local qs files."""
        budget = max(256, int(max_chars))
        sections = self._collectSections(max_sessions=max_sessions)
        blocks: List[str] = []
        sources: List[str] = []
        used = 0
        truncated = False
        for heading, src, body in sections:
            block = f"## {heading}\n{body}"
            sep = 2 if blocks else 0
            if used + sep + len(block) <= budget:
                blocks.append(block)
                sources.append(src)
                used += sep + len(block)
                continue
            rem = budget - used - sep
            if rem > 48:
                blocks.append(block[: rem - 3].rstrip() + "...")
                sources.append(src)
            truncated = True
            break
        return {
            "local_qs_dir": str(self.localQsDir()),
            "sources": sources,
            "context_text": "\n\n".join(blocks),
            "char_count": sum(len(b) for b in blocks),
            "truncated": truncated,
        }

    def buildSystemPrompt(
        self,
        persona: str = "supportive",
        *,
        max_chars: int = DEFAULT_MAX_CHARS,
        max_sessions: int = DEFAULT_MAX_SESSIONS,
    ) -> Dict[str, Any]:
        """Combine selected persona prompt and local longitudinal context."""
        p_doc = self.loadPersona(persona)
        c_doc = self.loadContext(max_chars=max_chars, max_sessions=max_sessions)
        parts = [
            p_doc["prompt"],
            "Privacy contract: This session is LAN-only and persisted as SENSITIVE.",
        ]
        if c_doc["context_text"]:
            parts.append("Longitudinal personal context:\n\n" + c_doc["context_text"])
        return {
            "persona": p_doc["name"],
            "persona_source": p_doc["source"],
            "context_sources": c_doc["sources"],
            "truncated": c_doc["truncated"],
            "system_prompt": "\n\n".join(parts),
        }
