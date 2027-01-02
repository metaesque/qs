"""Clean qs chat CLI subcommand family."""

import argparse
import json
from pathlib import Path
import sys
import time
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from mxy import qs  # ProviderSpec
from mxy.qs.takeout.gemini import catalog, corpus, digest, quota, store  # BucketClassifier, ChatCatalog, ChatHtmlRenderer, ChatInspector, ChatMirrorStore, ChatSearcher, ChatSelector, DigestBundler, HcipWaveChainer, HeaderCache, IndexCompiler, IntermediaryStore, ProvenanceReporter, StrategyChatExporter, TitleAuditor, TranscriptExporter, TurnExtractor

"""Clean qs chat {list,ls,stats,search,inspect,turn,transcript,digest,bundle,index,audit-titles,export-hcip} CLI."""

"""Clean qs chat {list,ls,stats,search,inspect,turn,transcript,digest,bundle,index,rename,audit-titles,export-hcip} CLI."""

import argparse
import json
from pathlib import Path
import sys
import time
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from mxy import qs  # ProviderSpec
from mxy.qs.takeout.gemini import catalog, corpus, digest, quota, store  # ChatCatalog, ChatHtmlRenderer, ChatInspector, ChatMirrorStore, ChatSearcher, ChatSelector, DigestBundler, StrategyChatExporter, HeaderCache, IndexCompiler, IntermediaryStore, ProvenanceReporter, TitleAuditor, TranscriptExporter, TurnExtractor


class _ExplicitLimitAction(argparse.Action):
    """Record explicit -n/--limit CLI overrides while keeping default=25."""

    def __call__(
        self,
        parser: argparse.ArgumentParser,
        namespace: argparse.Namespace,
        values: Any,
        option_string: Optional[str] = None,
    ) -> None:
        """Store integer limit and mark limit_explicit on namespace."""
        _ = (parser, option_string)
        setattr(namespace, self.dest, values)
        setattr(namespace, "limit_explicit", True)


class _AliasSubparsers:
    """Proxy argparse subparsers renaming a registered subcommand cleanly."""

    def __init__(
        self,
        sub: Any,
        rename_map: Mapping[str, Tuple[str, Sequence[str]]],
    ) -> None:
        """Bind underlying subparsers action and rename mapping."""
        self._sub = sub
        self._rename_map = rename_map

    def add_parser(self, name: str, **kwargs: Any) -> argparse.ArgumentParser:
        """Rename target subcommand while preserving flags and aliases."""
        if name in self._rename_map:
            new_name, extra_aliases = self._rename_map[name]
            existing = list(kwargs.get("aliases") or ())
            merged = list(dict.fromkeys([*existing, *extra_aliases]))
            if merged:
                kwargs["aliases"] = merged
            return self._sub.add_parser(new_name, **kwargs)
        return self._sub.add_parser(name, **kwargs)


class ChatCmd:
    """Implements the qs chat noun/verb command family and shared handlers."""

    @staticmethod
    def _resolveAccount(paths: Any, raw_account: Optional[str]) -> str:
        """Resolve explicit --account or single discovered local QS account."""
        if raw_account and str(raw_account).strip():
            return str(raw_account).strip()
        accounts = catalog.ChatCatalog.discoverAccounts(paths)
        if len(accounts) == 1:
            return accounts[0]
        if not accounts:
            root_rel = paths.lexicalRel(paths.streamRootDir())
            raise ValueError(
                f"No accounts found under qs/data/account/ or {root_rel}/; pass --account ACCOUNT."
            )
        raise ValueError(
            f"Multiple accounts discovered ({', '.join(accounts)}); pass --account ACCOUNT."
        )

    @staticmethod
    def _formatOutputs(rel_paths: Sequence[str], pattern_hint: str) -> List[str]:
        """Format <=20 output paths verbatim or >20 as pattern + sample count."""
        ordered = list(dict.fromkeys(str(p) for p in rel_paths if p))
        if not ordered:
            return [f"  Output pattern: {pattern_hint} (0 files written)"]
        if len(ordered) <= 20:
            return [f"  Output: {rel}" for rel in ordered]
        samples = ", ".join([*ordered[:3], ordered[-1]])
        return [
            f"  Output pattern: {pattern_hint} ({len(ordered)} files written; samples: {samples})"
        ]

    @staticmethod
    def _addListArgs(p_list: argparse.ArgumentParser) -> None:
        """Attach chat listing, provider, provenance, and width flags."""
        p_list.add_argument("-a", "--account", default=None, metavar="ACCOUNT")
        p_list.add_argument(
            "--provider",
            choices=qs.ProviderSpec.VALID_FILTERS,
            default=qs.ProviderSpec.FILTER_ALL,
            help="Filter chats by LLM provider: all, gemini, claude, chatgpt, or grok.",
        )
        p_list.add_argument(
            "--source",
            choices=catalog.ChatCatalog.VALID_SOURCES,
            default="all",
            help="Filter by capture source: all, gemx_harvest, gemx_live, or google_takeout.",
        )
        p_list.add_argument(
            "--sources",
            action="store_true",
            help="Inspect 3-source Takeout, Harvest, and Live provenance across catalog.",
        )
        p_list.add_argument("--recent-hours", type=float, default=None, metavar="HOURS")
        p_list.add_argument("-g", "--grep", default=None, metavar="REGEX")
        p_list.add_argument("-t", "--title", default=None, metavar="REGEX")
        p_list.add_argument(
            "--archetype",
            choices=("sprint", "rd", "worker", "dud", "other"),
            default=None,
        )
        p_list.add_argument("--sprints", action="store_true")
        p_list.add_argument(
            "-n", "--limit", type=int, default=25, action=_ExplicitLimitAction, metavar="N"
        )
        p_list.add_argument("--wide", action="store_true")
        p_list.add_argument("--full-id", action="store_true")
        p_list.add_argument("--json", action="store_true", dest="as_json")

    @staticmethod
    def _addSearchArgs(p_srch: argparse.ArgumentParser) -> None:
        """Attach regex search and formatting flags to chat search parser."""
        p_srch.add_argument("pattern", metavar="REGEX")
        p_srch.add_argument("-i", "--ignore-case", action="store_true")
        p_srch.add_argument("-a", "--account", default=None, metavar="ACCOUNT")
        p_srch.add_argument("-c", "--chat", action="append", dest="chat_ids", default=None, metavar="CHAT_ID")
        p_srch.add_argument("--role", choices=("user", "assistant"), default=None)
        p_srch.add_argument("--archetype", choices=catalog.ChatSearcher.VALID_ARCHETYPES, default=None)
        p_srch.add_argument("--since", default=None, metavar="YYYY-MM-DD")
        p_srch.add_argument("--until", default=None, metavar="YYYY-MM-DD")
        p_srch.add_argument("--thoughts", action="store_true")
        p_srch.add_argument("--summaries", action="store_true")
        p_srch.add_argument("--details", action="store_true")
        p_srch.add_argument("-m", "--max-matches", type=int, default=100, metavar="N")
        p_srch.add_argument("--compact", action="store_true")
        p_srch.add_argument("--json", action="store_true", dest="as_json")

    @staticmethod
    def _addBundleArgs(
        p_bun: argparse.ArgumentParser,
        default_mode: str,
        default_include_thoughts: bool = True,
    ) -> None:
        """Attach digest and bundle compaction flags to a subparser."""
        p_bun.add_argument("-a", "--account", default=None, metavar="ACCOUNT")
        p_bun.add_argument(
            "--provider",
            choices=qs.ProviderSpec.VALID_FILTERS,
            default=qs.ProviderSpec.FILTER_ALL,
        )
        p_bun.add_argument("-m", "--mode", choices=digest.DigestBundler.VALID_MODES, default=default_mode)
        p_bun.add_argument("--start", default=None, metavar="YYYY-MM-DD")
        p_bun.add_argument("--end", default=None, metavar="YYYY-MM-DD")
        p_bun.add_argument("-c", "--chat", action="append", dest="chat_ids", default=None, metavar="CHAT_ID")
        p_bun.add_argument("-g", "--grep", default=None, metavar="REGEX")
        p_bun.add_argument("--turns", default=None, metavar="RANGE")
        p_bun.add_argument(
            "--include-thoughts",
            action=argparse.BooleanOptionalAction,
            default=default_include_thoughts,
        )
        p_bun.add_argument("--max-tokens", type=int, default=digest.DigestBundler.DEFAULT_MAX_TOKENS)
        p_bun.add_argument("--min-turns", type=int, default=1, metavar="N")
        p_bun.add_argument("--exclude-auto-sprint", action="store_true")
        p_bun.add_argument("--limit", type=int, default=None, metavar="N")
        p_bun.add_argument("--reverse", action="store_true")
        p_bun.add_argument("--keep-probe-output", action="store_true")
        p_bun.add_argument("--max-pack-kb", type=int, default=None, metavar="KB")
        p_bun.add_argument("-o", "--output", default=None, metavar="PATH")

    @staticmethod
    def _addTranscriptArgs(p_tr: argparse.ArgumentParser) -> None:
        """Attach transcript export filter flags."""
        p_tr.add_argument("-a", "--account", default=None, metavar="ACCOUNT")
        p_tr.add_argument("-c", "--chat", action="append", dest="chat_ids", default=None, metavar="CHAT_ID")
        p_tr.add_argument("--start", default=None, metavar="YYYY-MM-DD")
        p_tr.add_argument("--end", default=None, metavar="YYYY-MM-DD")
        p_tr.add_argument("--include-workers", action="store_true")
        p_tr.add_argument("--include-duds", action="store_true")
        p_tr.add_argument("--json", action="store_true", dest="as_json")

    @classmethod
    def configureParser(cls, sub: Any) -> argparse.ArgumentParser:
        """Register the qs chat subcommand family on the root CLI parser."""
        p_chat = sub.add_parser(
            "chat",
            help="Inspect, search, bundle, index, and audit archived LLM chats.",
        )
        c_sub = p_chat.add_subparsers(dest="chat_action")

        cls._addListArgs(
            c_sub.add_parser("list", aliases=["ls"], help="List archived chats newest-first.")
        )
        p_st = c_sub.add_parser("stats", help="Print Tier-2 chat, turn, and volume summary.")
        p_st.add_argument("-a", "--account", default=None, metavar="ACCOUNT")
        p_st.add_argument("--top", type=int, default=10, metavar="N")
        p_st.add_argument("--json", action="store_true", dest="as_json")

        cls._addSearchArgs(c_sub.add_parser("search", help="Regex search across transcripts and mirrors."))
        quota.ChatInspector.configureParser(
            _AliasSubparsers(c_sub, {"inspect-chat": ("inspect", ("inspect-chat",))})
        )
        quota.TurnExtractor.configureParser(c_sub)
        cls._addTranscriptArgs(c_sub.add_parser("transcript", help="Export lossless transcript.md files."))
        digest.ChatHtmlRenderer.configureParser(c_sub)

        p_dig = c_sub.add_parser("digest", help="Generate a prose Markdown digest for a chat.")
        p_dig.add_argument("positional_chat_id", nargs="?", default=None, metavar="CHAT_ID")
        cls._addBundleArgs(p_dig, digest.DigestBundler.MODE_PROSE, default_include_thoughts=False)
        cls._addBundleArgs(
            c_sub.add_parser("bundle", help="Build compaction-safe Markdown chat bundles."),
            digest.DigestBundler.MODE_COMPRESSED,
            default_include_thoughts=True,
        )

        p_idx = c_sub.add_parser(
            "index", aliases=["index-chats"], help="Compile WORKSPACE_CHATS.md and monthly shards."
        )
        p_idx.add_argument("-a", "--account", default=None, metavar="ACCOUNT")
        p_idx.add_argument("-o", "--output", default=None, metavar="PATH")
        p_idx.add_argument("--json", action="store_true", dest="as_json")

        p_ren = c_sub.add_parser("rename", help="Update chat title in place across stores.")
        p_ren.add_argument("chat_id", metavar="CHAT_ID")
        p_ren.add_argument("title", nargs="+", metavar="TITLE")
        p_ren.add_argument("-a", "--account", default=None, metavar="ACCOUNT")
        p_ren.add_argument("--reason", default="manual_rename", metavar="REASON")
        p_ren.add_argument("--no-intermediary", action="store_true")
        p_ren.add_argument("--json", action="store_true", dest="as_json")

        catalog.TitleAuditor.configureParser(c_sub)
        catalog.BucketClassifier.configureParser(c_sub)
        corpus.StrategyChatExporter.configureParser(
            _AliasSubparsers(c_sub, {"export-hcip-chats": ("export-hcip", ("export-hcip-chats",))})
        )
        corpus.HcipWaveChainer.configureParser(c_sub)
        return p_chat

    @classmethod
    def runList(cls, paths: Any, args: argparse.Namespace) -> int:
        """Execute chat list/ls or 3-source provenance report."""
        if bool(getattr(args, "sources", False)):
            eff_lim = args.limit if bool(getattr(args, "limit_explicit", False)) else None
            p_res = catalog.ProvenanceReporter.analyzeCatalog(
                paths=paths,
                account=args.account,
                source=args.source,
                recent_hours=args.recent_hours,
                query_regex=args.grep,
                limit=eff_lim,
                title_regex=getattr(args, "title", None),
                archetype=getattr(args, "archetype", None),
                sprints_only=bool(getattr(args, "sprints", False)),
                provider=getattr(args, "provider", None),
            )
            if args.as_json:
                print(json.dumps(p_res, indent=2, ensure_ascii=False))
            else:
                print(catalog.ProvenanceReporter.formatReport(p_res))
            return 0
        res = catalog.ChatCatalog.listChats(
            paths=paths,
            account=args.account,
            source=args.source,
            recent_hours=args.recent_hours,
            query_regex=args.grep,
            limit=args.limit,
            title_regex=getattr(args, "title", None),
            archetype=getattr(args, "archetype", None),
            sprints_only=bool(getattr(args, "sprints", False)),
            provider=getattr(args, "provider", None),
        )
        if args.as_json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
        else:
            print(
                catalog.ChatCatalog.formatListTable(
                    res, wide=args.wide, full_id=args.full_id
                )
            )
        return 0

    @classmethod
    def runStats(cls, paths: Any, args: argparse.Namespace) -> int:
        """Print warm cached Tier-2 chat statistics summary or JSON."""
        account = cls._resolveAccount(paths, getattr(args, "account", None))
        idx = catalog.HeaderCache.buildStatsSummary(paths, account)
        if idx is None:
            print(
                f"No Tier-2 index found for {account}; run 'qs stream build gemini' first.",
                file=sys.stderr,
            )
            return 1
        if bool(getattr(args, "as_json", False)):
            print(json.dumps(idx, indent=2, ensure_ascii=False))
            return 0
        tot = idx.get("totals") or {}
        snaps = idx.get("ingested_snapshots") or []
        print(f"=== QS Gemini Apps Summary ({idx.get('account')}) ===")
        print(f"  Snapshots Ingested : {len(snaps)} ({', '.join(snaps) or 'none'})")
        print(
            f"  Date Span          : {tot.get('first_date_ymd')} .. {tot.get('last_date_ymd')} "
            f"({tot.get('day_count')} active days)"
        )
        print(
            f"  Conversations      : {tot.get('chat_count')} chats | "
            f"{tot.get('turn_count')} turns | {tot.get('canvas_count')} canvases"
        )
        p_mb = int(tot.get("prompt_chars") or 0) / 1e6
        r_mb = int(tot.get("response_chars") or 0) / 1e6
        print(
            f"  Text Volume        : Prompts {p_mb:.2f}M chars | "
            f"Responses {r_mb:.2f}M chars | Attachments {tot.get('attachment_count')}"
        )
        top_n = int(getattr(args, "top", 10) or 0)
        chats = list(idx.get("chats") or [])
        if chats and top_n > 0:
            ranked = sorted(
                chats,
                key=lambda c: (int(c.get("turn_count") or 0), int(c.get("response_chars") or 0)),
                reverse=True,
            )[:top_n]
            print(f"\nTop {len(ranked)} Chats by Turn Count:")
            for c in ranked:
                files_n = len(c.get("emitted_files") or ())
                print(
                    f"  - [{c['chat_id']}] {c.get('turn_count'):3d} turns | "
                    f"{c.get('first_date_ymd')} | {files_n:2d} files | {c.get('title')}"
                )
        return 0

    @classmethod
    def runSearch(cls, paths: Any, args: argparse.Namespace) -> int:
        """Execute regex search across archived chat transcripts and mirrors."""
        res = catalog.ChatSearcher.search(
            paths=paths,
            pattern=args.pattern,
            ignore_case=args.ignore_case,
            account=args.account,
            chat_ids=args.chat_ids,
            role=args.role,
            archetype=args.archetype,
            since_ymd=args.since,
            until_ymd=args.until,
            include_thoughts=args.thoughts,
            include_summaries=args.summaries,
            include_details=args.details,
            max_matches=args.max_matches,
        )
        if args.as_json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
        else:
            rendered = (
                catalog.ChatSearcher.formatCompactLines(res)
                if args.compact
                else catalog.ChatSearcher.formatGrepLines(res)
            )
            if rendered:
                print(rendered)
        return 0

    @classmethod
    def runBundle(
        cls, paths: Any, args: argparse.Namespace, *, is_digest: bool = False
    ) -> int:
        """Execute chat bundle or single-chat prose digest generation."""
        chat_ids = list(args.chat_ids or [])
        pos_cid = getattr(args, "positional_chat_id", None)
        if pos_cid and pos_cid not in chat_ids:
            chat_ids.insert(0, pos_cid)
        meta = catalog.ChatCatalog.bundleChats(
            paths=paths,
            is_digest=is_digest,
            account=args.account,
            output_dir_or_file=args.output,
            mode=args.mode,
            chat_ids=chat_ids or None,
            start_ymd=args.start,
            end_ymd=args.end,
            query_regex=args.grep,
            min_turns=args.min_turns,
            exclude_auto_sprint=args.exclude_auto_sprint,
            limit_chats=args.limit,
            reverse=args.reverse,
            collapse_probe_results=not args.keep_probe_output,
            max_pack_kb=args.max_pack_kb,
            include_thoughts=args.include_thoughts,
            turns_spec=args.turns,
            max_tokens=args.max_tokens,
            provider=getattr(args, "provider", None),
        )
        print(catalog.ChatCatalog.formatBundleReport(meta, is_digest=is_digest))
        return 0

    @classmethod
    def runTranscript(
        cls, paths: Any, args: argparse.Namespace, *, tag: str = "[TRANSCRIPT]"
    ) -> int:
        """Export lossless qs/data/analysis/{chat_id}/transcript.md files."""
        show_prog = not bool(getattr(args, "as_json", False))
        if show_prog:
            print(
                f"{tag} Scanning catalog and writing 6-tick transcript.md files...",
                file=sys.stderr,
                flush=True,
            )
        res = digest.TranscriptExporter.exportCatalog(
            paths=paths,
            account=args.account,
            chat_ids=args.chat_ids,
            start_ymd=args.start,
            end_ymd=args.end,
            include_workers=args.include_workers,
            include_duds=args.include_duds,
            show_progress=show_prog,
        )
        if args.as_json:
            serial = {
                **res,
                "items": [
                    {k: str(v) if isinstance(v, Path) else v for k, v in it.items()}
                    for it in res["items"]
                ],
            }
            print(json.dumps(serial, indent=2, ensure_ascii=False))
        else:
            print(
                f"{tag} Exported={res['exported_count']} transcript.md file(s) | "
                f"Skipped={res['skipped_by_archetype']}"
            )
            for ln in cls._formatOutputs(
                res["output_rel_paths"], "qs/data/analysis/<chat_id>/transcript.md"
            ):
                print(ln)
        return 0

    @classmethod
    def runIndex(cls, paths: Any, args: argparse.Namespace) -> int:
        """Compile WORKSPACE_CHATS.md and monthly CHATS_TURNS_YYYY_MM.md shards."""
        out_p = Path(args.output).expanduser().resolve() if args.output else None
        local_q = paths.dataDir() / "local"
        has_local = local_q.is_dir()
        res = catalog.IndexCompiler.compileIndexes(
            paths=paths,
            account=args.account,
            root_out_path=out_p,
            docs_out_dir=local_q if has_local else None,
        )
        root_rel = paths.lexicalRel(res["root_path"])
        shard_rels = [paths.lexicalRel(p) for p in res["shard_paths"]]
        shard_pat = (
            "qs/data/local/CHATS_TURNS_YYYY_MM.md"
            if has_local
            else "qs/docs/CHATS_TURNS_YYYY_MM.md"
        )
        if bool(getattr(args, "as_json", False)):
            print(
                json.dumps(
                    {
                        **res,
                        "root_path": str(res["root_path"]),
                        "shard_paths": [str(p) for p in res["shard_paths"]],
                    },
                    indent=2,
                )
            )
        else:
            print(
                f"[INDEX-CHATS] Indexed={res['indexed_chat_count']} | "
                f"Root={root_rel} ({res['root_bytes']} B) | Shards={len(shard_rels)}"
            )
            for ln in cls._formatOutputs([root_rel, *shard_rels], shard_pat):
                print(ln)
        return 0

    @classmethod
    def _resolveRenameId(cls, paths: Any, account: str, raw_id: str) -> str:
        """Resolve exact chat_id in O(1) before falling back to ChatSelector."""
        tok = str(raw_id or "").strip()
        low = tok.lower()
        if (
            low
            and low != "latest"
            and ".." not in low
            and store.ChatMirrorStore.SAFE_ID_RE.match(low)
        ):
            m_json = paths.chatMirrorsDir(account) / low / "chat.json"
            i_json = store.IntermediaryStore(paths, account).chatPath(low)
            if m_json.is_file() or i_json.is_file():
                return low
        resolved = catalog.ChatSelector.resolveIds(
            paths, [tok], account=account, strict=True
        )
        return resolved[0]

    @classmethod
    def runRename(cls, paths: Any, args: argparse.Namespace) -> int:
        """Update a chat title in place across mirror, Tier-2, and HeaderCache."""
        t0 = time.perf_counter()
        account = cls._resolveAccount(paths, getattr(args, "account", None))
        raw_title = getattr(args, "title", "")
        new_title = (
            " ".join(str(part) for part in raw_title).strip()
            if isinstance(raw_title, (list, tuple))
            else str(raw_title or "").strip()
        )
        if not new_title:
            print("Error: title must be non-empty.", file=sys.stderr)
            return 1
        chat_id = cls._resolveRenameId(paths, account, str(getattr(args, "chat_id", "")))
        sync_inter = not bool(getattr(args, "no_intermediary", False))
        reason = str(getattr(args, "reason", "manual_rename") or "manual_rename")
        m_store = store.ChatMirrorStore(paths=paths, account=account)
        res = m_store.updateChatTitle(
            chat_id, new_title, reason=reason, sync_intermediary=sync_inter
        )
        if not res.get("ok"):
            print(
                f"Error: chat {chat_id!r} not found for account {account!r}.",
                file=sys.stderr,
            )
            return 1
        hc = catalog.HeaderCache.patchTitle(paths, account, chat_id, new_title)
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        written = list(res.get("written_paths") or ())
        if hc.get("updated") and hc.get("cache_path"):
            written.append(str(hc["cache_path"]))
        payload = {
            **res,
            "header_cache_updated": bool(hc.get("updated")),
            "header_cache_hit": bool(hc.get("cache_hit")),
            "elapsed_ms": elapsed_ms,
            "written_paths": written,
        }
        if bool(getattr(args, "as_json", False)):
            print(json.dumps(payload, indent=2, ensure_ascii=False))
        else:
            status = "UPDATED" if payload["updated"] else "UNCHANGED"
            print(
                f"[CHAT-RENAME] {status} {chat_id} ({elapsed_ms:.1f}ms) | "
                f"{payload.get('previous_title', '')} -> {new_title}"
            )
            for ln in cls._formatOutputs(written, "qs/data/stream/gemini/.../chat.json"):
                print(ln)
        return 0

    @classmethod
    def runCli(cls, paths: Any, args: argparse.Namespace) -> int:
        """Dispatch parsed qs chat <action> arguments to the matching handler."""
        action = str(getattr(args, "chat_action", "") or "list").strip().lower()
        if action in ("list", "ls"):
            return cls.runList(paths, args)
        if action == "stats":
            return cls.runStats(paths, args)
        if action == "search":
            return cls.runSearch(paths, args)
        if action in ("inspect", "inspect-chat"):
            return int(quota.ChatInspector.runCli(paths, args))
        if action == "turn":
            return int(quota.TurnExtractor.runCli(paths, args))
        if action == "transcript":
            return cls.runTranscript(paths, args)
        if action == "html":
            return int(digest.ChatHtmlRenderer.runCli(paths, args))
        if action == "bundle":
            return cls.runBundle(paths, args, is_digest=False)
        if action == "digest":
            return cls.runBundle(paths, args, is_digest=True)
        if action in ("index", "index-chats"):
            return cls.runIndex(paths, args)
        if action == "rename":
            return cls.runRename(paths, args)
        if action == "audit-titles":
            return int(catalog.TitleAuditor.runCli(paths, args))
        if action == "classify":
            return int(catalog.BucketClassifier.runCli(paths, args))
        if action in ("export-hcip", "export-hcip-chats"):
            return int(corpus.StrategyChatExporter.runCli(paths, args))
        if action == "hcip-waves":
            return int(corpus.HcipWaveChainer.runCli(paths, args))
        raise ValueError(f"Unknown chat action: {action!r}")
