"""Raw turn CommonMark extractor across Gemini mirrors and Tier-2 JSON."""

import argparse
from pathlib import Path
import re
import sys
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from mxy import qs  # Paths
from mxy.core import workspace  # AtomicFileWriter
from mxy.qs.takeout.gemini import catalog, store  # ChatCatalog, HeaderCache, ChatSyncAuditor


class TurnExtractor:
    """Resolves one chat turn and renders raw prompt, thinking, or response."""

    TURN_ANCHOR_RE = re.compile(r"#(?:Turn|T)(\d+)\s*$", re.IGNORECASE)
    TURN_TOKEN_RE = re.compile(r"^#?(?:Turn|T)?(-?\d+)$", re.IGNORECASE)
    BACKTICK_RUN_RE = re.compile(r"\x60+")

    def __init__(
        self,
        paths: Optional[Any] = None,
        clock_fn: Optional[Callable[[], float]] = None,
    ) -> None:
        """Bind Paths and optional deterministic epoch clock callback."""
        self.paths = paths or qs.Paths()
        self._clock_fn = clock_fn

    @classmethod
    def splitAnchor(cls, raw_selector: str) -> Tuple[str, Optional[str]]:
        """Split optional trailing #TurnK anchor from a raw chat selector."""
        text = str(raw_selector or "").strip()
        match = cls.TURN_ANCHOR_RE.search(text)
        anchor_turn = match.group(1) if match else None
        clean = catalog.ChatCatalog.normSelector(text)
        return (clean or "latest"), anchor_turn

    @classmethod
    def parseTurnSpec(
        cls, turn_spec: Optional[str | int], total_turns: int
    ) -> int:
        """Resolve 1-based turn index, 'last', or negative offset in 1..N."""
        if total_turns < 1:
            raise ValueError("Target chat contains zero turns.")
        raw = str("last" if turn_spec is None else turn_spec).strip()
        if not raw or raw.lower() in ("last", "latest"):
            return total_turns
        match = cls.TURN_TOKEN_RE.match(raw)
        if not match:
            raise ValueError(
                f"Invalid turn selector {turn_spec!r}; use 1..{total_turns} or 'last'."
            )
        idx = int(match.group(1))
        if idx < 0:
            idx = total_turns + 1 + idx
        if idx < 1 or idx > total_turns:
            raise ValueError(
                f"Turn {turn_spec!r} out of range for chat with {total_turns} turn(s)."
            )
        return idx

    @classmethod
    def chooseFence(cls, text: str, min_ticks: int = 3) -> str:
        """Return a backtick fence strictly longer than any inner run."""
        max_inner = max(
            (len(m.group(0)) for m in cls.BACKTICK_RUN_RE.finditer(str(text or ""))),
            default=0,
        )
        count = max(int(min_ticks), max_inner) + 1
        return "\x60" * max(4 if max_inner >= 3 else int(min_ticks) + 1, count)

    @classmethod
    def wrapFence(cls, text: str, info_tag: str = "markdown") -> str:
        """Wrap raw Markdown text inside a collision-safe N+1 backtick fence."""
        body = str(text or "").rstrip("\n")
        fence = cls.chooseFence(body, min_ticks=3)
        header = f"{fence}{info_tag}".rstrip()
        return f"{header}\n{body}\n{fence}" if body else f"{header}\n{fence}"

    def resolveChat(
        self, selector: str = "latest", account: Optional[str] = None
    ) -> Tuple[str, str]:
        """Resolve latest, exact, prefix, >=6-hex suffix, or sprint_id."""
        clean_sel, _ = self.splitAnchor(selector)
        return catalog.ChatSelector.resolveChat(
            self.paths, selector=clean_sel, account=account, allow_latest=True
        )

    def _mirrorTurnDirs(
        self, account: str, chat_id: str, turn_idx: int
    ) -> List[Path]:
        """Return candidate mirror turns/{NNN} directories in priority order."""
        sub = f"{turn_idx :03d}"
        dirs: List[Path] = []
        if account:
            dirs.append(self.paths.chatMirrorsDir(account) / chat_id / "turns" / sub)
        dirs.append(
            self.paths.dataDir() / "gemini" / "mirrors" / chat_id / "turns" / sub
        )
        for acct in catalog.ChatCatalog.discoverAccounts(self.paths):
            cand = self.paths.chatMirrorsDir(acct) / chat_id / "turns" / sub
            if cand not in dirs:
                dirs.append(cand)
        return dirs

    @staticmethod
    def _readMirrorPart(
        dirs: List[Path], filename: str
    ) -> Tuple[Optional[str], Optional[Path]]:
        """Read first existing UTF-8 mirror Markdown file across dirs."""
        for turn_dir in dirs:
            fpath = turn_dir / filename
            if fpath.is_file():
                return fpath.read_text(encoding="utf-8").replace("\r\n", "\n"), fpath
        return None, None

    def _loadHydratedChat(self, account: str, chat_id: str) -> Any:
        """Hydrate and deduplicate canonical Chat across mirror and Tier-2."""
        chat = catalog.HeaderCache.hydrateChat(self.paths, account, chat_id)
        if chat is None:
            raise ValueError(
                f"Unable to hydrate chat {chat_id!r} for account {account!r}."
            )
        m_dir = self.paths.chatMirrorsDir(account) / chat_id
        if m_dir.is_dir():
            store.ChatSyncAuditor.hydrateMirrorTurns(m_dir, chat)
        chat.dedupTurns()
        return chat

    def extractTurn(
        self,
        selector: str = "latest",
        turn_spec: Optional[str | int] = None,
        account: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Resolve chat turn reading mirror Markdown first and JSON fallback."""
        clean_sel, anchor_turn = self.splitAnchor(selector)
        eff_spec = turn_spec if turn_spec is not None else (anchor_turn or "last")
        acct, cid = self.resolveChat(selector=clean_sel, account=account)
        chat = self._loadHydratedChat(acct, cid)
        total = len(chat.turns)
        t_idx = self.parseTurnSpec(eff_spec, total)
        turn = chat.turns[t_idx - 1]
        cand_dirs = self._mirrorTurnDirs(acct, cid, t_idx)

        p_md, p_file = self._readMirrorPart(cand_dirs, "prompt.md")
        t_md, t_file = self._readMirrorPart(cand_dirs, "thinking.md")
        r_md, r_file = self._readMirrorPart(cand_dirs, "response.md")
        part_sources = {
            "prompt": self.paths.lexicalRel(p_file) if p_file else "chat_json",
            "thinking": (
                self.paths.lexicalRel(t_file)
                if t_file is not None
                else ("chat_json" if turn.thinking_markdown is not None else "absent")
            ),
            "response": self.paths.lexicalRel(r_file) if r_file else "chat_json",
        }
        return {
            "account": acct,
            "chat_id": chat.chat_id,
            "title": chat.title(),
            "turn_index": t_idx,
            "total_turns": total,
            "date_ymd": turn.date_ymd,
            "prompt_markdown": p_md if p_md is not None else turn.prompt.markdown,
            "thinking_markdown": (
                t_md if t_md is not None else (turn.thinking_markdown or "")
            ),
            "response_markdown": (
                r_md if r_md is not None else turn.response.markdown
            ),
            "part_sources": part_sources,
        }

    @classmethod
    def formatOutput(
        cls,
        extracted: Mapping[str, Any],
        include_prompt: bool = False,
        include_thinking: bool = False,
        all_parts: bool = False,
        fence: bool = False,
    ) -> str:
        """Render selected turn part(s) as raw CommonMark or N+1 fenced block."""
        if all_parts:
            want_p, want_t, want_r = True, True, True
        elif include_prompt or include_thinking:
            want_p, want_t, want_r = bool(include_prompt), bool(include_thinking), False
        else:
            want_p, want_t, want_r = False, False, True

        chosen: List[Tuple[str, str]] = []
        if want_p:
            chosen.append(("Prompt", str(extracted.get("prompt_markdown") or "")))
        if want_t:
            chosen.append(("Thinking", str(extracted.get("thinking_markdown") or "")))
        if want_r:
            chosen.append(("Response", str(extracted.get("response_markdown") or "")))

        if len(chosen) == 1 and not all_parts:
            raw_out = chosen[0][1].rstrip("\n")
        else:
            t_idx = int(extracted.get("turn_index") or 1)
            cid8 = str(extracted.get("chat_id") or "")[ : 8]
            blocks = [
                f"## Turn {t_idx} {label} ({cid8})\n\n{body.rstrip()}"
                for label, body in chosen
            ]
            raw_out = "\n\n---\n\n".join(blocks).rstrip("\n")
        return cls.wrapFence(raw_out) if fence else raw_out

    @classmethod
    def configureParser(cls, sub: Any) -> argparse.ArgumentParser:
        """Register zero-CWD turn subcommand on qs_takeout.py."""
        p_trn = sub.add_parser(
            "turn",
            help="Print raw CommonMark turn Markdown from mirror or Chat JSON.",
        )
        p_trn.add_argument(
            "chat_selector", nargs="?", default="latest", metavar="CHAT_ID_OR_LATEST",
            help="Chat ID, prefix, >=6-hex suffix, sprint_id, @chat:id, or latest.",
        )
        p_trn.add_argument(
            "turn_selector", nargs="?", default=None, metavar="TURN_OR_LAST",
            help="1-based turn index, negative offset, or last (default).",
        )
        p_trn.add_argument("-a", "--account", default=None, metavar="ACCOUNT")
        p_trn.add_argument("--prompt", action="store_true")
        p_trn.add_argument("--thinking", action="store_true")
        p_trn.add_argument("--all-parts", action="store_true", dest="all_parts")
        p_trn.add_argument("--fence", action="store_true")
        p_trn.add_argument("-o", "--output", default=None, metavar="PATH")
        return p_trn

    @classmethod
    def runCli(
        cls,
        paths: Any,
        args: argparse.Namespace,
        clock_fn: Optional[Callable[[], float]] = None,
    ) -> int:
        """Execute qs_takeout.py turn subcommand and emit raw Markdown."""
        try:
            extracted = cls(paths=paths, clock_fn=clock_fn).extractTurn(
                selector=getattr(args, "chat_selector", "latest"),
                turn_spec=getattr(args, "turn_selector", None),
                account=getattr(args, "account", None),
            )
            rendered = cls.formatOutput(
                extracted,
                include_prompt=bool(getattr(args, "prompt", False)),
                include_thinking=bool(getattr(args, "thinking", False)),
                all_parts=bool(getattr(args, "all_parts", False)),
                fence=bool(getattr(args, "fence", False)),
            )
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1

        out_raw = getattr(args, "output", None)
        if out_raw:
            out_path = Path(out_raw).expanduser().resolve()
            workspace.AtomicFileWriter.write_text_atomic(out_path, rendered + "\n")
            print(f"  Output: {paths.lexicalRel(out_path)}")
            return 0
        print(rendered)
        return 0


def _bindTurnExtAliases() -> None:
    """Bind legacy snake_case method descriptors onto TurnExtractor."""
    for alias, target in (
        ("split_anchor", "splitAnchor"),
        ("parse_turn_spec", "parseTurnSpec"),
        ("choose_fence", "chooseFence"),
        ("wrap_fence", "wrapFence"),
        ("resolve_target_chat", "resolveChat"),
        ("extract_turn", "extractTurn"),
        ("format_output", "formatOutput"),
        ("configure_subparser", "configureParser"),
        ("run_cli", "runCli"),
    ):
        setattr(TurnExtractor, alias, TurnExtractor.__dict__[target])


_bindTurnExtAliases()
