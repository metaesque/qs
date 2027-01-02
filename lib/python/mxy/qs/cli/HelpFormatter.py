"""Canonical dnd-style pipe-alias help formatter and alias expander for mqs."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

_TOP_HELP_TOKENS = frozenset({"helpsh", "help", "-h", "--help"})
_FLAG_HELP_TOKENS = frozenset({"helpsh", "-h", "--help"})
_ROOT_VALUE_OPTS = frozenset({"--projects-root", "--archive-root"})


class HelpFormatter:
    """Renders col-28 dnd-style mqs help and rewrites pipe aliases."""

    COL_DESC = 28
    TAGLINE = "The CLI for Metaxy Quantified Self & Digital Twin."
    _SPECS: Tuple[Dict[str, Any], ...] = (
        {
            "name": "get",
            "alias": "gt",
            "summary": "Acquire guides, Takeout catalog, or unpack",
            "bare_help": False,
            "verbs": (
                ("guide", "gd", "Print stream data acquisition checklists"),
                ("takeout", "tk", "Unpack ~/Downloads Takeout archives"),
                ("catalog", "ct", "List 60-service Google Takeout priority tiers"),
                ("accounts", "ac", "List Chrome profiles and /u/N Takeout slots"),
                ("request", "rq", "Plan or open authenticated /u/N Takeout export"),
            ),
        },
        {
            "name": "stream",
            "alias": "st",
            "summary": "Build, stats, search, or list QS streams",
            "bare_help": True,
            "verbs": (
                ("build", "bd", "Build Tier-2 ledgers for registered streams"),
                ("stats", "ss", "Show Tier-2 day, event, and scope counts"),
                ("search", "sr", "Regex search across Tier-2 daily ledgers"),
                ("list", "ls", "List discovered Stream plugins and scopes"),
            ),
        },
        {
            "name": "daily",
            "alias": "dl",
            "summary": "Render privacy-gated daily HTML timelines",
            "bare_help": False,
            "verbs": (
                ("build", "bd", "Build privacy-gated per-day HTML timelines"),
                ("all", "al", "Build full unredacted per-day HTML timelines"),
            ),
        },
        {
            "name": "chat",
            "alias": "ch",
            "summary": "Inspect, search, bundle, and synthesize chats",
            "bare_help": False,
            "verbs": (
                ("list", "ls", "List archived chats newest-first"),
                ("stats", "ss", "Print warm Tier-2 chat and turn statistics"),
                ("search", "sr", "Regex search across transcripts and mirrors"),
                ("inspect", "in", "Inspect 4-way chat provenance and API cost"),
                ("turn", "tn", "Extract raw CommonMark from one chat turn"),
                ("transcript", "tr", "Export lossless 6-tick transcript.md files"),
                ("html", "ht", "Render standalone zero-CDN chat HTML page"),
                ("digest", "dg", "Render prose Markdown digest for a chat"),
                ("bundle", "bn", "Build compaction-safe chat Markdown bundles"),
                ("index", "ix", "Compile WORKSPACE_CHATS.md and month shards"),
                ("rename", "rn", "Update chat title across mirror and Tier-2"),
                ("audit-titles", "at", "Audit or apply compact scope: outcome titles"),
                ("classify", "cl", "Audit 4-bucket chat privacy and topic tags"),
                ("export-hcip", "eh", "Export HCIP strategy chats to 5-file dirs"),
                ("hcip-waves", "hw", "Filter HCIP chats and chain 5-file waves"),
            ),
        },
        {
            "name": "memory",
            "alias": "mm",
            "summary": "Query, add, compile, harvest, or weave memory",
            "bare_help": False,
            "verbs": (
                ("query", "qr", "Search or filter durable MEM/STORY records"),
                ("add", "ad", "Upsert a durable MEM or STORY record"),
                ("compile", "cm", "Compile MEMORY.md and STORIES_INDEX.md"),
                ("harvest", "hv", "Harvest MEM and STORY rows from Layer-A"),
                ("story-weaver", "sw", "Compile privacy-tiered Digital Twin packs"),
            ),
        },
        {
            "name": "quota",
            "alias": "qt",
            "summary": "Analyze multi-provider API cost and 5h quota",
            "bare_help": False,
            "verbs": (
                ("status", "st", "Analyze multi-provider API cost and KV ROI"),
                ("calibrate", "cb", "Calibrate per-tier 5-hour quota burn rates"),
            ),
        },
        {
            "name": "maint",
            "alias": "mt",
            "summary": "Verify ledgers, migrate, audit, and pack",
            "bare_help": True,
            "verbs": (
                ("pb", "p", "Verify or convert Tier-2 Protobuf ledgers"),
                ("migrate-paths", "mp", "Migrate legacy Tier-2 dirs to stream layout"),
                ("migrate-tier1", "m1", "Compact Takeout snapshots into pack shards"),
                ("sync-audit", "sa", "Audit and repair Takeout vs GemX mirrors"),
                ("clean-shims", "cs", "Purge unreferenced internal shims and .bak"),
                ("export-queue", "eq", "Export Layer-A/Layer-B chat synthesis waves"),
                ("sprint-pack", "sp", "Bundle sprint digests and velocity card"),
                ("sprint-audit", "su", "Export sprint audit waves and Thrash Pareto"),
                ("reconstruct-takeout", "rt", "Verify O(1)-RAM Takeout shard parity"),
                ("audit-privacy", "ap", "Audit unclassified scopes, dirs, and domains"),
            ),
        },
    )
    _BY_NAME: Dict[str, Dict[str, Any]] = {s["name"]: s for s in _SPECS}
    _BY_ALIAS: Dict[str, str] = {s["alias"]: s["name"] for s in _SPECS}

    @classmethod
    def categories(cls) -> Tuple[str, ...]:
        """Return ordered canonical mqs CLI category names."""
        return tuple(s["name"] for s in cls._SPECS)

    @classmethod
    def resolveCat(cls, token: str) -> Optional[str]:
        """Resolve a category name or short alias to its canonical name."""
        key = (token or "").strip().lower()
        if key in cls._BY_NAME:
            return key
        return cls._BY_ALIAS.get(key)

    @classmethod
    def resolveVerb(cls, category: str, token: str) -> Optional[str]:
        """Resolve a verb or short alias inside category to canonical verb."""
        cat = cls.resolveCat(category)
        if cat is None:
            return None
        key = (token or "").strip().lower()
        for verb, alias, _desc in cls._BY_NAME[cat]["verbs"]:
            if key in (verb, alias):
                return str(verb)
        return None

    @classmethod
    def defaultExecPath(cls) -> str:
        """Resolve canonical qs/bin/mqs or qs/bin/qs.py path without CWD."""
        bin_dir = Path(__file__).resolve().parents[5] / "bin"
        mqs_path = bin_dir / "mqs"
        if mqs_path.is_file():
            return str(mqs_path)
        return str(bin_dir / "qs.py")

    @staticmethod
    def _clipLine(text: str, max_cols: int) -> str:
        """Clip one command row cleanly to max_cols without backticks."""
        clean = text.replace("`", "'")
        if len(clean) <= max_cols:
            return clean
        return clean[: max(1, max_cols - 3)].rstrip() + "..."

    @classmethod
    def _formatRow(cls, left: str, desc: str, max_cols: int) -> str:
        """Format one pipe-alias row with description aligned at column 28."""
        pad = max(1, cls.COL_DESC - len(left))
        return cls._clipLine(f"{left}{' ' * pad}{desc}", max_cols)

    @classmethod
    def renderHelpsh(
        cls,
        max_cols: int = 80,
        exec_path: Optional[str] = None,
    ) -> str:
        """Render canonical dnd-style pipe-alias help with col-28 alignment."""
        resolved = (exec_path or cls.defaultExecPath()).replace("`", "'")
        lines = [
            f"{resolved} {cls.TAGLINE}",
            cls._formatRow("  shell|sh", "Start an interactive shell", max_cols),
        ]
        for spec in cls._SPECS:
            lines.append(
                cls._formatRow(
                    f"  {spec['name']}|{spec['alias']}",
                    spec["summary"],
                    max_cols,
                )
            )
            for verb, alias, desc in spec["verbs"]:
                lines.append(
                    cls._formatRow(f"    {verb}|{alias}", desc, max_cols)
                )
        return "\n".join(lines) + "\n"

    @classmethod
    def renderCatHelp(cls, category: str, max_cols: int = 80) -> str:
        """Render <=80-col dnd-style pipe-alias help for one category."""
        cat = cls.resolveCat(category)
        if cat is None:
            return f"Unknown category: {category}\n"
        spec = cls._BY_NAME[cat]
        lines = [
            cls._formatRow(f"{cat}|{spec['alias']}", spec["summary"], max_cols)
        ]
        for verb, alias, desc in spec["verbs"]:
            lines.append(cls._formatRow(f"  {verb}|{alias}", desc, max_cols))
        return "\n".join(lines) + "\n"

    @staticmethod
    def _splitRootOpts(argv: Sequence[str]) -> Tuple[List[str], List[str]]:
        """Split leading global --projects-root and --archive-root flags."""
        tokens = [str(t) for t in argv]
        idx = 0
        n = len(tokens)
        while idx < n:
            tok = tokens[idx]
            if tok in _ROOT_VALUE_OPTS and (idx + 1) < n:
                idx += 2
                continue
            if any(tok.startswith(f"{opt}=") for opt in _ROOT_VALUE_OPTS):
                idx += 1
                continue
            break
        return tokens[:idx], tokens[idx:]

    @classmethod
    def inspectHelp(cls, argv: Sequence[str]) -> Optional[Tuple[str, str]]:
        """Return ('top', '') or ('category', cat) when argv asks for help."""
        _lead, rest = cls._splitRootOpts(argv)
        if not rest:
            return ("top", "")
        head = rest[0].lower()
        if head in ("-h", "--help", "helpsh"):
            return ("top", "")
        if head == "help":
            if len(rest) >= 2:
                cat = cls.resolveCat(rest[1])
                if cat is not None:
                    return ("category", cat)
            return ("top", "")
        cat = cls.resolveCat(head)
        if cat is None:
            return None
        if len(rest) == 1 and bool(cls._BY_NAME[cat]["bare_help"]):
            return ("category", cat)
        if len(rest) == 2 and rest[1].lower() in (_TOP_HELP_TOKENS | _FLAG_HELP_TOKENS):
            return ("category", cat)
        return None

    @classmethod
    def expandArgv(cls, argv: Sequence[str]) -> List[str]:
        """Expand category and verb pipe-aliases into canonical CLI tokens."""
        lead, rest = cls._splitRootOpts(argv)
        if not rest or rest[0].startswith("-"):
            return [*lead, *rest]
        cat = cls.resolveCat(rest[0])
        if cat is None:
            return [*lead, *rest]
        tail = list(rest[1:])
        if not tail or tail[0].startswith("-"):
            return [*lead, cat, *tail]
        verb = cls.resolveVerb(cat, tail[0])
        if cat == "get":
            if verb == "guide":
                return [*lead, "get", *tail[1:]]
            if verb is not None:
                return [*lead, "get", verb, *tail[1:]]
            return [*lead, "get", *tail]
        if cat == "daily":
            if verb == "build":
                return [*lead, "daily", *tail[1:]]
            if verb == "all":
                return [*lead, "daily", "--max-tier", "all", *tail[1:]]
            return [*lead, "daily", *tail]
        if verb is not None:
            return [*lead, cat, verb, *tail[1:]]
        return [*lead, cat, *tail]
