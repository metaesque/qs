"""Clean qs memory {query,add,compile,harvest,story-weaver} and qs quota {status,calibrate} CLI."""

import argparse
from typing import Any, List, Mapping, Sequence, Tuple

from mxy.qs import memory  # MemoryHarvester, MemoryStore, TwinCompiler
from mxy.qs.takeout.gemini import quota  # QuotaReporter, SprintQuotaCalibrator


class _AliasSubparsers:
    """Proxy argparse subparsers renaming a single subcommand on add_parser."""

    def __init__(
        self,
        sub: Any,
        rename_map: Mapping[str, Tuple[str, Sequence[str]]],
    ) -> None:
        """Bind subparsers action and rename mapping."""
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


class MemoryQuotaCmd:
    """Implements qs memory and qs quota noun/verb command families."""

    @classmethod
    def configMemory(cls, sub: Any) -> argparse.ArgumentParser:
        """Register qs memory {query,add,compile,harvest,story-weaver}."""
        p_mem = sub.add_parser(
            "memory",
            help="Query, add, compile, harvest, or weave durable QS memories.",
        )
        m_sub = p_mem.add_subparsers(dest="memory_action")

        p_q = m_sub.add_parser("query", help="Search or filter durable MEM/STORY records.")
        p_q.add_argument("pattern", nargs="?", default=None, metavar="REGEX")
        p_q.add_argument("--story", default=None, metavar="SLUG")
        p_q.add_argument("--privacy-tier", default=None, metavar="TIER")
        p_q.add_argument("--include-archived", action="store_true")
        p_q.add_argument("-o", "--output", default=None, metavar="PATH")
        p_q.add_argument("--json", action="store_true", dest="as_json")

        p_add = m_sub.add_parser("add", help="Upsert a durable MEM or STORY record.")
        p_add.add_argument("payload", metavar="JSON_OR_TEXT")
        p_add.add_argument("--slug", default=None, metavar="SLUG")
        p_add.add_argument("--privacy-tier", default=None, metavar="TIER")
        p_add.add_argument("--json", action="store_true", dest="as_json")

        p_comp = m_sub.add_parser("compile", help="Compile MEMORY.md and STORIES_INDEX.md.")
        p_comp.add_argument("--json", action="store_true", dest="as_json")

        memory.MemoryHarvester.configureParser(
            _AliasSubparsers(m_sub, {"harvest-memories": ("harvest", ("harvest-memories",))})
        )
        memory.TwinCompiler.configureParser(m_sub)
        return p_mem

    @classmethod
    def configQuota(cls, sub: Any) -> argparse.ArgumentParser:
        """Register qs quota {status,calibrate} subcommands."""
        p_q = sub.add_parser(
            "quota",
            help="Analyze multi-provider API cost, KV-cache ROI, and 5h quota calibration.",
        )
        q_sub = p_q.add_subparsers(dest="quota_action")
        quota.QuotaReporter.configureParser(
            _AliasSubparsers(q_sub, {"quota": ("status", ("report",))})
        )
        quota.SprintQuotaCalibrator.configureParser(
            _AliasSubparsers(q_sub, {"calibrate-quota": ("calibrate", ())})
        )
        return p_q

    @staticmethod
    def _parseMemoryStoreArgs(argv: Sequence[str]) -> argparse.Namespace:
        """Parse forwarded argv through canonical MemoryStore.configureParser."""
        tmp = argparse.ArgumentParser(prog="qs memory")
        sub = tmp.add_subparsers(dest="subcommand")
        memory.MemoryStore.configureParser(sub)
        return tmp.parse_args(["memory", *argv])

    @classmethod
    def _runMemoryQuery(cls, paths: Any, args: argparse.Namespace) -> int:
        """Forward qs memory query flags to MemoryStore.runCli."""
        fwd: List[str] = []
        pattern = getattr(args, "pattern", None)
        story = getattr(args, "story", None)
        tier = getattr(args, "privacy_tier", None)
        if pattern:
            fwd.extend(["--search", str(pattern)])
        elif not story and not tier:
            fwd.extend(["--search", ".*"])
        if story:
            fwd.extend(["--story", str(story)])
        if tier:
            fwd.extend(["--privacy-tier", str(tier)])
        if bool(getattr(args, "include_archived", False)):
            fwd.append("--include-archived")
        out_p = getattr(args, "output", None)
        if out_p:
            fwd.extend(["-o", str(out_p)])
        if bool(getattr(args, "as_json", False)):
            fwd.append("--json")
        return int(memory.MemoryStore.runCli(paths, cls._parseMemoryStoreArgs(fwd)))

    @classmethod
    def _runMemoryAdd(cls, paths: Any, args: argparse.Namespace) -> int:
        """Forward qs memory add flags to MemoryStore.runCli."""
        fwd: List[str] = ["--add", str(args.payload)]
        slug = getattr(args, "slug", None)
        if slug:
            fwd.extend(["--slug", str(slug)])
        tier = getattr(args, "privacy_tier", None)
        if tier:
            fwd.extend(["--privacy-tier", str(tier)])
        if bool(getattr(args, "as_json", False)):
            fwd.append("--json")
        return int(memory.MemoryStore.runCli(paths, cls._parseMemoryStoreArgs(fwd)))

    @classmethod
    def runMemory(cls, paths: Any, args: argparse.Namespace) -> int:
        """Dispatch parsed qs memory <action> command."""
        action = str(getattr(args, "memory_action", "") or "compile").strip().lower()
        if action == "query":
            return cls._runMemoryQuery(paths, args)
        if action == "add":
            return cls._runMemoryAdd(paths, args)
        if action == "compile":
            fwd = ["--json"] if bool(getattr(args, "as_json", False)) else []
            return int(memory.MemoryStore.runCli(paths, cls._parseMemoryStoreArgs(fwd)))
        if action in ("harvest", "harvest-memories"):
            return int(memory.MemoryHarvester.runCli(paths, args))
        if action == "story-weaver":
            return int(memory.TwinCompiler.runCli(paths, args))
        raise ValueError(f"Unknown memory action: {action!r}")

    @classmethod
    def runQuota(cls, paths: Any, args: argparse.Namespace) -> int:
        """Dispatch parsed qs quota {status,calibrate} command."""
        action = str(getattr(args, "quota_action", "") or "status").strip().lower()
        if action in ("status", "report"):
            if not hasattr(args, "days"):
                tmp = argparse.ArgumentParser(prog="qs quota")
                sub = tmp.add_subparsers(dest="subcommand")
                quota.QuotaReporter.configureParser(sub)
                args = tmp.parse_args(["quota"])
            return int(quota.QuotaReporter.runCli(paths, args))
        if action == "calibrate":
            return int(quota.SprintQuotaCalibrator.runCli(paths, args))
        raise ValueError(f"Unknown quota action: {action!r}")
