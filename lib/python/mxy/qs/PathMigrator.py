"""Non-destructive on-disk directory migrator for QS Tier-1 and Tier-2 paths."""

from pathlib import Path
from typing import Any, Dict, List, Mapping


class PathMigrator:
    """Safely migrates legacy intermediary/ and gemini_apps/ dirs without data loss."""

    TARGET_TIER2_DIR = "stream"
    TARGET_GEMINI_STREAM = "gemini"

    @classmethod
    def _mergeDir(
        cls,
        src: Path,
        dst: Path,
        dry_run: bool,
        conflicts: List[Dict[str, str]],
    ) -> int:
        """Move non-conflicting children from src into existing dst directory."""
        moved = 0
        for child in sorted(src.iterdir(), key=lambda p: p.name):
            target = dst / child.name
            if not target.exists() and not target.is_symlink():
                if not dry_run:
                    child.rename(target)
                moved += 1
            elif (
                child.is_dir()
                and not child.is_symlink()
                and target.is_dir()
                and not target.is_symlink()
            ):
                moved += cls._mergeDir(child, target, dry_run, conflicts)
            else:
                conflicts.append({"src": str(child), "dst": str(target)})
        if not dry_run and not any(src.iterdir()):
            src.rmdir()
        return moved

    @classmethod
    def _moveOrMerge(
        cls,
        paths: Any,
        label: str,
        src: Path,
        dst: Path,
        dry_run: bool,
        conflicts: List[Dict[str, str]],
    ) -> Dict[str, Any]:
        """Atomically rename src to dst or merge non-destructively when dst exists."""
        src_rel = paths.lexicalRel(src)
        dst_rel = paths.lexicalRel(dst)
        if src == dst or not (src.exists() or src.is_symlink()):
            return {"label": label, "action": "absent", "src": src_rel, "dst": dst_rel, "moved": 0}
        if src.is_symlink():
            conflicts.append({"src": str(src), "dst": str(dst)})
            return {"label": label, "action": "symlink_skip", "src": src_rel, "dst": dst_rel, "moved": 0}
        if not dst.exists() and not dst.is_symlink():
            if not dry_run:
                dst.parent.mkdir(parents=True, exist_ok=True)
                src.rename(dst)
            return {"label": label, "action": "rename", "src": src_rel, "dst": dst_rel, "moved": 1}
        if dst.is_dir() and not dst.is_symlink() and src.is_dir():
            moved = cls._mergeDir(src, dst, dry_run, conflicts)
            return {"label": label, "action": "merge", "src": src_rel, "dst": dst_rel, "moved": moved}
        conflicts.append({"src": str(src), "dst": str(dst)})
        return {"label": label, "action": "conflict", "src": src_rel, "dst": dst_rel, "moved": 0}

    @classmethod
    def migrate(cls, paths: Any, dry_run: bool = False) -> Dict[str, Any]:
        """Migrate qs/data/intermediary -> stream and gemini_apps -> gemini safely."""
        data_dir = paths.dataDir()
        legacy_t2 = data_dir / paths.LEGACY_TIER2_DIR
        target_t2 = data_dir / cls.TARGET_TIER2_DIR
        legacy_gem = paths.LEGACY_STREAM_GEMINI
        target_gem = cls.TARGET_GEMINI_STREAM
        cas_root = data_dir / paths.TIER1_CAS_DIR

        actions: List[Dict[str, Any]] = []
        conflicts: List[Dict[str, str]] = []

        t2_step = cls._moveOrMerge(
            paths, "tier2_root", legacy_t2, target_t2, dry_run, conflicts
        )
        actions.append(t2_step)

        gem_t2_src = target_t2 / legacy_gem
        if dry_run and not gem_t2_src.exists() and (legacy_t2 / legacy_gem).is_dir():
            gem_t2_src = legacy_t2 / legacy_gem
        gem_t2_step = cls._moveOrMerge(
            paths, "tier2_gemini", gem_t2_src, target_t2 / target_gem, dry_run, conflicts
        )
        actions.append(gem_t2_step)

        gem_t1_step = cls._moveOrMerge(
            paths,
            "tier1_gemini",
            cas_root / legacy_gem,
            cas_root / target_gem,
            dry_run,
            conflicts,
        )
        actions.append(gem_t1_step)

        changed = [a for a in actions if a["action"] in ("rename", "merge")]
        receipts = list(dict.fromkeys(a["dst"] for a in changed))
        return {
            "dry_run": bool(dry_run),
            "migrated": bool(changed) and not dry_run,
            "planned_changes": len(changed),
            "actions": actions,
            "conflicts": conflicts,
            "output_rel_paths": receipts,
        }

    @classmethod
    def plan(cls, paths: Any) -> Dict[str, Any]:
        """Preview pending Tier-1 and Tier-2 directory migrations without mutating disk."""
        return cls.migrate(paths, dry_run=True)

    @classmethod
    def autoMigrate(cls, paths: Any) -> Dict[str, Any]:
        """Run migrate automatically once active Paths constants target new names."""
        if (
            paths.TIER2_DIR == paths.LEGACY_TIER2_DIR
            and paths.STREAM_GEMINI == paths.LEGACY_STREAM_GEMINI
        ):
            return {
                "dry_run": False,
                "migrated": False,
                "skipped": True,
                "reason": "legacy_active",
                "actions": [],
                "conflicts": [],
                "output_rel_paths": [],
            }
        data_dir = paths.dataDir()
        candidates = (
            data_dir / paths.LEGACY_TIER2_DIR,
            data_dir / cls.TARGET_TIER2_DIR / paths.LEGACY_STREAM_GEMINI,
            data_dir / paths.TIER1_CAS_DIR / paths.LEGACY_STREAM_GEMINI,
        )
        if not any(p.exists() for p in candidates):
            return {
                "dry_run": False,
                "migrated": False,
                "skipped": True,
                "reason": "clean",
                "actions": [],
                "conflicts": [],
                "output_rel_paths": [],
            }
        res = cls.migrate(paths, dry_run=False)
        res["skipped"] = False
        res["reason"] = "migrated"
        return res

    @classmethod
    def formatReport(cls, result: Mapping[str, Any]) -> str:
        """Render <=80-column plain-text migration summary with Output receipts."""
        tag = "[MIGRATE-PATHS DRY-RUN]" if result.get("dry_run") else "[MIGRATE-PATHS]"
        lines = [
            f"{tag} changes={result.get('planned_changes', 0)} "
            f"conflicts={len(result.get('conflicts') or ())}"
        ]
        for act in result.get("actions") or ():
            if act.get("action") == "absent":
                continue
            line = f"  {act['label']}: {act['action']} {act['src']} -> {act['dst']}"
            lines.append(line[:80])
        for rel in result.get("output_rel_paths") or ():
            lines.append(f"  Output: {rel}"[:80])
        return "\n".join(lines)
