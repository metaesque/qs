"""Clean qs maint and qs get noun/verb subcommand handlers."""

import argparse
import json
import shutil
import subprocess
from typing import Any, Callable, Dict, List, Optional

from mxy import qs  # PathMigrator, ShimCleaner
from mxy.qs import privacy, proto, takeout  # AcquisitionGuide, PrivacyAuditor, ProgressReporter, ProtoCli, TakeoutCatalog, TakeoutExtractor
from mxy.qs.takeout import tier1  # TakeoutReconstructor, Tier1Migrator
from mxy.qs.takeout.gemini import corpus, digest, store  # ChatSyncAuditor, ForensicPacker, SprintAuditWaveExporter, SprintEpisodeLedger, WavePreflight


class _VerbosityAction(argparse.Action):
    """Parse -V (as 1), -V 2, or --verbosity 2 without eating stream names."""

    def __call__(
        self,
        parser: argparse.ArgumentParser,
        namespace: argparse.Namespace,
        values: Any,
        option_string: Optional[str] = None,
    ) -> None:
        """Store integer verbosity level and rescue non-numeric positional tokens."""
        _ = (parser, option_string)
        if values is None:
            setattr(namespace, self.dest, 1)
            return
        raw = str(values).strip()
        try:
            level = int(raw)
        except ValueError:
            setattr(namespace, self.dest, 1)
            extra = list(getattr(namespace, "_extra_targets", None) or [])
            extra.append(raw)
            setattr(namespace, "_extra_targets", extra)
            return
        if level < 0:
            raise ValueError(f"Verbosity level must be >= 0, got {level}.")
        setattr(namespace, self.dest, level)


class MaintCmd:
    """Implements qs maint {10 tools} and qs get {guide,catalog,takeout}."""

    @staticmethod
    def _addSprintPackParser(sub: Any) -> argparse.ArgumentParser:
        """Attach sprint-pack subparser with velocity and era-pareto flags."""
        p_sp = sub.add_parser(
            "sprint-pack",
            help="Bundle compact sprint failure digests and velocity scorecard.",
        )
        p_sp.add_argument("chat_ids", nargs="*", metavar="CHAT_IDS")
        p_sp.add_argument("-a", "--account", default=None, metavar="ACCOUNT")
        p_sp.add_argument("--last", type=int, default=None, dest="last_n", metavar="N")
        p_sp.add_argument("--unreviewed", action="store_true")
        p_sp.add_argument("--tier-audit", action="store_true", dest="tier_audit")
        p_sp.add_argument("--era-pareto", action="store_true", dest="era_pareto")
        mode_grp = p_sp.add_mutually_exclusive_group()
        mode_grp.add_argument("--failures-only", action="store_true", dest="failures_only")
        mode_grp.add_argument("--full", action="store_true")
        p_sp.add_argument("-o", "--output", default=None, metavar="PATH")
        disp = p_sp.add_mutually_exclusive_group()
        disp.add_argument("--stage", action="store_true")
        disp.add_argument("--send", action="store_true")
        p_sp.add_argument("--chat-scope", default=None, metavar="SCOPE")
        p_sp.add_argument("--bridge-url", default="http://127.0.0.1:8766", metavar="URL")
        p_sp.add_argument("-q", "--quiet", action="store_true")
        p_sp.add_argument("--json", action="store_true", dest="as_json")
        return p_sp

    @classmethod
    def configMaint(cls, sub: Any) -> argparse.ArgumentParser:
        """Register qs maint subcommands (pb, migrate, audit, pack, shims)."""
        p_m = sub.add_parser(
            "maint",
            help="Run ledger verification, migrations, audits, and sprint packing.",
        )
        m_sub = p_m.add_subparsers(dest="maint_action")

        proto.ProtoCli.configureParser(m_sub)
        p_mig = m_sub.add_parser(
            "migrate-paths",
            help="Migrate legacy Tier-2 qs/data paths to canonical stream layout safely.",
        )
        p_mig.add_argument("--dry-run", action="store_true")
        p_mig.add_argument("--json", action="store_true", dest="as_json")

        tier1.Tier1Migrator.configureParser(m_sub)
        store.ChatSyncAuditor.configureParser(m_sub)
        qs.ShimCleaner.configureParser(m_sub)
        corpus.WavePreflight.configureParser(m_sub)
        cls._addSprintPackParser(m_sub)
        digest.SprintAuditWaveExporter.configureParser(m_sub)
        tier1.TakeoutReconstructor.configureParser(m_sub)
        privacy.PrivacyAuditor.configureParser(m_sub)
        return p_m

    @classmethod
    def configGet(cls, sub: Any) -> argparse.ArgumentParser:
        """Register qs get [<stream_or_takeout>...] acquisition and unpacker CLI."""
        p_g = sub.add_parser(
            "get",
            help="Print acquisition guides, list Takeout catalog, or unpack Downloads.",
        )
        p_g.add_argument(
            "targets",
            nargs="*",
            metavar="STREAM_OR_TAKEOUT",
            help="Stream/service names, 'takeout' to unpack ~/Downloads, or 'catalog'.",
        )
        p_g.add_argument(
            "-V",
            "--verbosity",
            nargs="?",
            default=0,
            action=_VerbosityAction,
            metavar="LEVEL",
            help="Detailed checklist verbosity (pass -V or -V 2).",
        )
        p_g.add_argument("-a", "--account", default=None, metavar="ACCOUNT")
        p_g.add_argument("-d", "--downloads-dir", default=None, metavar="DIR")
        p_g.add_argument(
            "--tier",
            choices=tuple(takeout.TakeoutCatalog.TIER_LABELS.keys()),
            default=None,
            help="Filter 'qs get catalog' by WMH priority tier A..F.",
        )
        p_g.add_argument("--service", action="append", dest="services", default=None)
        p_g.add_argument("--no-ingest", action="store_true")
        p_g.add_argument("--remove-archives", action="store_true")
        p_g.add_argument("--keep-raw", action="store_true")
        p_g.add_argument("--reingest-all", action="store_true")
        p_g.add_argument(
            "--run",
            action="store_true",
            help="Invoke 'qchrome history all' for 'qs get chrome' when available on PATH.",
        )
        p_g.add_argument("-q", "--quiet", action="store_true")
        p_g.add_argument("--dry-run", action="store_true")
        p_g.add_argument("--json", action="store_true", dest="as_json")
        return p_g

    @classmethod
    def runMigratePaths(cls, paths: Any, args: argparse.Namespace) -> int:
        """Execute migrate-paths via qs.PathMigrator."""
        res = qs.PathMigrator.migrate(
            paths, dry_run=bool(getattr(args, "dry_run", False))
        )
        if bool(getattr(args, "as_json", False)):
            print(json.dumps(res, indent=2, ensure_ascii=False))
        else:
            print(qs.PathMigrator.formatReport(res))
        return 0

    @classmethod
    def runSprintPack(cls, paths: Any, args: argparse.Namespace) -> int:
        """Execute sprint-pack or standalone --era-pareto with Output receipts."""
        era_pareto = bool(getattr(args, "era_pareto", False))
        has_targets = bool(args.chat_ids) or args.last_n is not None or bool(args.unreviewed)
        show_prog = not bool(getattr(args, "as_json", False)) and not bool(getattr(args, "quiet", False))
        stage = "pareto" if (era_pareto and not has_targets) else "pack"
        prog = takeout.ProgressReporter.forStdout(stage=stage, enabled=show_prog)
        if era_pareto and not has_targets:
            p_res = digest.SprintEpisodeLedger.runEraPareto(
                paths=paths, account=args.account, output_path=args.output, progress=prog
            )
            if args.as_json:
                print(json.dumps(p_res, indent=2, ensure_ascii=False))
                return 0
            print(str(p_res["pareto_markdown"]).rstrip())
            print(f"  Output: {p_res['ledger_rel_path']}\n  Output: {p_res['output_rel_path']}")
            return 0
        dispatch_mode = "send" if args.send else ("stage" if args.stage else None)
        tier_audit = bool(getattr(args, "tier_audit", False))
        res = digest.ForensicPacker.packSprints(
            paths=paths,
            chat_selectors=args.chat_ids,
            last_n=args.last_n,
            unreviewed=bool(args.unreviewed),
            account=args.account,
            output_path=args.output,
            dispatch_mode=dispatch_mode,
            chat_scope=args.chat_scope,
            bridge_url=args.bridge_url,
            compact=not bool(getattr(args, "full", False)),
            tier_audit=tier_audit,
            progress=prog,
        )
        if era_pareto:
            p_res = digest.SprintEpisodeLedger.runEraPareto(
                paths=paths, account=args.account, progress=prog
            )
            res["era_pareto"] = p_res["summary"]
            res["era_pareto_md"] = p_res["pareto_markdown"]
            res["episode_ledger_rel_path"] = p_res["ledger_rel_path"]
        if args.as_json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
            return 0
        cls._printSprintPack(res, tier_audit=tier_audit, era_pareto=era_pareto)
        return 0

    @staticmethod
    def _printSprintPack(
        res: Any, *, tier_audit: bool, era_pareto: bool
    ) -> None:
        """Render sprint-pack summary, dispatch status, and Output receipts."""
        mode_lbl = "COMPACT" if res["compact"] else "FULL"
        print(
            f"[SPRINT-PACK] Mode={mode_lbl} | Sprints={res['packed_count']} | "
            f"Bytes={res['output_bytes']:,} / Raw={res['raw_pack_bytes']:,} "
            f"(Saved {res['saved_bytes']:,} B, {res['savings_pct']:.1f}%) -> {res['output_rel_path']}"
        )
        disp = res["dispatch"]
        if disp is not None:
            if disp.get("ok", True):
                scope_lbl = disp["request"].get("chat_scope") or "current"
                print(
                    f"  [DISPATCH] {disp['request']['mode'].upper()} -> {scope_lbl} ({disp['endpoint']})"
                )
            else:
                print(f"  [WARN] {disp.get('warning') or disp.get('error')}")
        item_lbl = "Digest" if res["compact"] else "Transcript"
        for t_rel in res["transcript_rel_paths"]:
            print(f"  {item_lbl}: {t_rel}")
        if tier_audit and res.get("tier_audit_md"):
            print("\n" + str(res["tier_audit_md"]).rstrip())
        if era_pareto and res.get("era_pareto_md"):
            print("\n" + str(res["era_pareto_md"]).rstrip())
            print(f"  Output: {res['episode_ledger_rel_path']}")
        print(f"  Output: {res['output_rel_path']}")

    @classmethod
    def runMaint(cls, paths: Any, args: argparse.Namespace) -> int:
        """Dispatch parsed qs maint <action> command."""
        action = str(getattr(args, "maint_action", "") or "").strip().lower()
        runners = {
            "pb": proto.ProtoCli.runCli,
            "migrate-paths": cls.runMigratePaths,
            "migrate-tier1": tier1.Tier1Migrator.runCli,
            "sync-audit": store.ChatSyncAuditor.runCli,
            "clean-shims": qs.ShimCleaner.runCli,
            "sprint-pack": cls.runSprintPack,
            "sprint-audit": digest.SprintAuditWaveExporter.runCli,
            "reconstruct-takeout": tier1.TakeoutReconstructor.runCli,
            "audit-privacy": privacy.PrivacyAuditor.runCli,
        }
        if action == "export-queue":
            show_prog = not bool(getattr(args, "as_json", False))
            return int(
                corpus.WavePreflight.runCli(paths, args, show_progress=show_prog)
            )
        if action in runners:
            return int(runners[action](paths, args))
        raise ValueError(f"Unknown maint action: {action!r}")

    @staticmethod
    def _runQchrome(
        *,
        dry_run: bool = False,
        which_fn: Optional[Callable[[str], Optional[str]]] = None,
        runner_fn: Optional[Callable[..., Any]] = None,
    ) -> Dict[str, Any]:
        """Invoke 'qchrome history all' when available on PATH."""
        w_fn = which_fn if which_fn is not None else shutil.which
        exe = w_fn("qchrome")
        cmd = "qchrome history all"
        if not exe:
            return {
                "invoked": False,
                "available": False,
                "command": cmd,
                "returncode": 127,
                "message": "qchrome not found on PATH; install qchrome or sync qs/data/raw/chrome/ manually.",
            }
        if dry_run:
            return {
                "invoked": False,
                "available": True,
                "dry_run": True,
                "executable": str(exe),
                "command": cmd,
                "returncode": 0,
                "message": f"[DRY-RUN] Would run: {exe} history all",
            }
        r_fn = runner_fn if runner_fn is not None else subprocess.run
        proc = r_fn([str(exe), "history", "all"], check=False)
        rc = int(getattr(proc, "returncode", 0) or 0)
        return {
            "invoked": True,
            "available": True,
            "executable": str(exe),
            "command": cmd,
            "returncode": rc,
            "message": f"Ran {exe} history all (exit {rc}).",
        }

    @classmethod
    def runGet(
        cls,
        paths: Any,
        args: argparse.Namespace,
        *,
        which_fn: Optional[Callable[[str], Optional[str]]] = None,
        runner_fn: Optional[Callable[..., Any]] = None,
    ) -> int:
        """Execute qs get (unpack takeout, print catalog, or show/run guide)."""
        extra = list(getattr(args, "_extra_targets", None) or [])
        raw_targets = list(getattr(args, "targets", None) or [])
        targets = [str(t).strip() for t in [*extra, *raw_targets] if str(t).strip()]
        low = [t.lower() for t in targets]
        as_json = bool(getattr(args, "as_json", False))

        if "takeout" in low:
            extra_svcs = [t for t in targets if t.lower() != "takeout"]
            merged_svcs: List[str] = list(getattr(args, "services", None) or [])
            merged_svcs.extend(extra_svcs)
            eff_ns = argparse.Namespace(**vars(args))
            eff_ns.services = merged_svcs or None
            return int(takeout.TakeoutExtractor.runCli(paths, eff_ns))

        if low and low[0] == "catalog":
            tier = getattr(args, "tier", None)
            svcs = (
                takeout.TakeoutCatalog.byTier(tier)
                if tier
                else takeout.TakeoutCatalog.allServices()
            )
            if as_json:
                print(json.dumps({"count": len(svcs), "services": svcs}, indent=2))
            else:
                print(takeout.TakeoutCatalog.formatTable(svcs))
            return 0

        verbosity = int(getattr(args, "verbosity", 0) or 0)
        guide = takeout.AcquisitionGuide.renderGuide(
            targets, verbosity=verbosity, account=getattr(args, "account", None)
        )
        run_res: Optional[Dict[str, Any]] = None
        if bool(getattr(args, "run", False)) and "chrome" in low:
            run_res = cls._runQchrome(
                dry_run=bool(getattr(args, "dry_run", False)),
                which_fn=which_fn,
                runner_fn=runner_fn,
            )

        if as_json:
            payload: Dict[str, Any] = {
                "targets": targets,
                "verbosity": verbosity,
                "guide": guide,
            }
            if run_res is not None:
                payload["qchrome"] = run_res
            print(json.dumps(payload, indent=2, ensure_ascii=False))
        else:
            print(guide)
            if run_res is not None:
                print(f"\n[QCHROME] {run_res['message']}")
        if run_res is not None and int(run_res.get("returncode") or 0) != 0:
            return 1
        return 0
