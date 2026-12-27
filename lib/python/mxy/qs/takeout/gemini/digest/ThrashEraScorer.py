"""Pre- vs. post-v1.13.33 sprint thrash era classifier and scorecard renderer."""

import json
from pathlib import Path
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .SprintEpisodeLedger import SprintEpisodeLedger

_SEMVER_RE = re.compile(r"(?:^|\bv?)(\d+)\.(\d+)(?:\.(\d+))?\b")


class ThrashEraScorer:
    """Computes pre- vs. post-v1.13.33 ghost-draft and dup-chip scorecards."""

    CUTOFF_VERSION: Tuple[int, int, int] = (1, 13, 33)
    CUTOFF_LABEL: str = "v1.13.33"
    ERA_PRE: str = "pre-v1.13.33"
    ERA_POST: str = "post-v1.13.33"
    SUM_FIELDS: Tuple[str, ...] = (
        "total_tokens", "wasted_repair_turns", "wasted_repair_tokens",
        "pure_thrash_turns", "pure_thrash_tokens", "ghost_repair_turns",
        "ghost_repair_tokens", "dup_chip_turns", "dup_chip_count",
        "dup_chip_tokens", "canned_error_turns", "canned_error_tokens",
        "std_repair_turns", "std_repair_tokens",
    )

    @staticmethod
    def fmtTok(count: int) -> str:
        """Format an integer token count into a compact <=8-char ASCII label."""
        val = max(0, int(count))
        if val >= 1_000_000:
            return f"{val / 1_000_000.0 :.2f}M"
        if val >= 1_000:
            return f"{val / 1_000.0 :.1f}k"
        return str(val)

    @classmethod
    def parseSemver(cls, raw_ver: Optional[str]) -> Optional[Tuple[int, int, int]]:
        """Extract (major, minor, patch) tuple from a version string or None."""
        txt = str(raw_ver or "").strip()
        if not txt or txt.lower().startswith("era"):
            return None
        m = _SEMVER_RE.search(txt)
        if not m:
            return None
        return (int(m.group(1)), int(m.group(2)), int(m.group(3) or 0))

    @classmethod
    def classifyEra(
        cls, raw_ver: Optional[str], cutoff: Tuple[int, int, int] = CUTOFF_VERSION
    ) -> str:
        """Classify engine_version into pre-v1.13.33 or post-v1.13.33 cohort."""
        parsed = cls.parseSemver(raw_ver)
        if parsed is not None and parsed >= tuple(cutoff):
            return cls.ERA_POST
        return cls.ERA_PRE

    @staticmethod
    def _normScopeCid(raw_scope: Any) -> str:
        """Extract lowercase chat_id from /app/ pathnames, URLs, or raw IDs."""
        tok = str(raw_scope or "").strip()
        if "/app/" in tok:
            tok = tok.split("/app/", 1)[1]
        for sep in ("/", "#", "?"):
            tok = tok.split(sep, 1)[0]
        if tok.lower().startswith("@chat:"):
            tok = tok[6 : ]
        return tok.strip().lower()

    @classmethod
    def resolveVersion(
        cls, chat: Any, ledger: Optional[Mapping[str, Any]] = None
    ) -> str:
        """Resolve engine_version from sprint ledger metadata or chat turns."""
        l_map = ledger if isinstance(ledger, Mapping) else {}
        for key in ("engine_version", "gemx_version", "version"):
            raw = str(l_map.get(key) or "").strip()
            if raw:
                norm = f"v{raw}" if raw[0].isdigit() else raw
                return re.sub(r"[^A-Za-z0-9_.-]+", "-", norm)[:16]
        return SprintEpisodeLedger.inferEngineVersion(chat, l_map)

    @classmethod
    def _loadLedgerVersions(cls, paths: Any) -> Tuple[Dict[str, str], Dict[str, str]]:
        """Read explicit engine/gemx versions from tasks/data/sprints/*.json."""
        p_root = getattr(paths, "projects_root", None)
        sp_dir = Path(p_root) / "tasks" / "data" / "sprints" if p_root else None
        if sp_dir is None or not sp_dir.is_dir():
            return {}, {}
        by_cid: Dict[str, str] = {}
        by_sid: Dict[str, str] = {}
        for p in sorted(sp_dir.glob("*.json")):
            try:
                raw = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError, TypeError):
                continue
            if not isinstance(raw, Mapping):
                continue
            ver = ""
            for key in ("engine_version", "gemx_version", "version"):
                cand = str(raw.get(key) or "").strip()
                if cand:
                    norm = f"v{cand}" if cand[0].isdigit() else cand
                    ver = re.sub(r"[^A-Za-z0-9_.-]+", "-", norm)[ : 16]
                    break
            if not ver:
                continue
            sid = str(raw.get("sprint_id") or p.stem).strip().lower()
            if sid:
                by_sid[sid] = ver
            scopes = [raw.get("chat_id"), raw.get("chat_scope"), *(raw.get("chat_ids") or ())]
            for b in raw.get("batches") or ():
                if isinstance(b, Mapping) and b.get("chat_scope"):
                    scopes.append(b.get("chat_scope"))
            for sc in scopes:
                cid = cls._normScopeCid(sc)
                if cid:
                    by_cid[cid] = ver
        return by_cid, by_sid

    @classmethod
    def enrichTargets(
        cls, paths: Any, ledger_by_cid: Dict[str, Dict[str, Any]], sigs: Dict[str, str]
    ) -> None:
        """Backfill explicit ledger engine_version onto target dicts and sigs."""
        by_cid, by_sid = cls._loadLedgerVersions(paths)
        if not by_cid and not by_sid:
            return
        for cid in list(sigs.keys()):
            low = cid.lower()
            entry = dict(ledger_by_cid.get(cid) or {})
            sid = str(entry.get("sprint_id") or "").strip().lower()
            ver = str(entry.get("engine_version") or by_cid.get(low) or by_sid.get(sid) or "")
            if ver:
                entry["engine_version"] = ver
                ledger_by_cid[cid] = entry
                sigs[cid] = f"{sigs[cid]}|{ver}"

    @classmethod
    def scoreCohort(
        cls, era: str, rows: Sequence[Mapping[str, Any]]
    ) -> Dict[str, Any]:
        """Aggregate ghost-repair, duplicate-chip, and waste metrics for era."""
        totals = {k: sum(int(r.get(k) or 0) for r in rows) for k in cls.SUM_FIELDS}
        sp_n = len(rows)
        turns_n = sum(int(r.get("active_turns") or 0) for r in rows)
        tok_n = totals["total_tokens"]
        t_den = float(max(1, turns_n))
        tok_den = float(max(1, tok_n))
        sp_den = float(max(1, sp_n))
        gh_t, ch_t = totals["ghost_repair_turns"], totals["dup_chip_turns"]
        return {
            "era": era,
            "sprint_count": sp_n,
            "thrash_sprint_count": sum(1 for r in rows if int(r.get("pure_thrash_turns") or 0) > 0),
            "ghost_sprint_count": sum(1 for r in rows if int(r.get("ghost_repair_turns") or 0) > 0),
            "dup_chip_sprint_count": sum(1 for r in rows if int(r.get("dup_chip_turns") or 0) > 0),
            "active_turns": turns_n,
            **totals,
            "ghost_turn_rate_pct": round((gh_t * 100.0) / t_den, 2) if turns_n > 0 else 0.0,
            "ghost_token_pct": round((totals["ghost_repair_tokens"] * 100.0) / tok_den, 2) if tok_n > 0 else 0.0,
            "ghost_per_sprint": round(gh_t / sp_den, 3) if sp_n > 0 else 0.0,
            "dup_chip_turn_rate_pct": round((ch_t * 100.0) / t_den, 2) if turns_n > 0 else 0.0,
            "dup_chip_token_pct": round((totals["dup_chip_tokens"] * 100.0) / tok_den, 2) if tok_n > 0 else 0.0,
            "dup_chip_per_sprint": round(totals["dup_chip_count"] / sp_den, 3) if sp_n > 0 else 0.0,
            "pure_thrash_token_pct": round((totals["pure_thrash_tokens"] * 100.0) / tok_den, 2) if tok_n > 0 else 0.0,
            "wasted_token_pct": round((totals["wasted_repair_tokens"] * 100.0) / tok_den, 2) if tok_n > 0 else 0.0,
        }

    @classmethod
    def compareEras(
        cls, rows: Sequence[Mapping[str, Any]],
        cutoff: Tuple[int, int, int] = CUTOFF_VERSION,
    ) -> Dict[str, Any]:
        """Compare pre- vs. post-v1.13.33 ghost-draft and dup-chip thrash."""
        pre_rows: List[Mapping[str, Any]] = []
        post_rows: List[Mapping[str, Any]] = []
        for row in rows:
            raw_bucket = str(row.get("era_bucket") or "").strip()
            if raw_bucket in (cls.ERA_PRE, cls.ERA_POST) and tuple(cutoff) == cls.CUTOFF_VERSION:
                era = raw_bucket
            else:
                era = cls.classifyEra(str(row.get("engine_version") or ""), cutoff=cutoff)
            if era == cls.ERA_POST:
                post_rows.append(row)
            else:
                pre_rows.append(row)
        pre = cls.scoreCohort(cls.ERA_PRE, pre_rows)
        post = cls.scoreCohort(cls.ERA_POST, post_rows)
        rel_red = lambda a, b: round(((a - b) * 100.0) / a, 1) if a > 0.0 else 0.0
        deltas = {
            "ghost_turn_rate_delta_pct": round(post["ghost_turn_rate_pct"] - pre["ghost_turn_rate_pct"], 2),
            "ghost_token_pct_delta": round(post["ghost_token_pct"] - pre["ghost_token_pct"], 2),
            "ghost_per_sprint_delta": round(post["ghost_per_sprint"] - pre["ghost_per_sprint"], 3),
            "dup_chip_turn_rate_delta_pct": round(post["dup_chip_turn_rate_pct"] - pre["dup_chip_turn_rate_pct"], 2),
            "dup_chip_token_pct_delta": round(post["dup_chip_token_pct"] - pre["dup_chip_token_pct"], 2),
            "pure_thrash_token_pct_delta": round(post["pure_thrash_token_pct"] - pre["pure_thrash_token_pct"], 2),
            "wasted_token_pct_delta": round(post["wasted_token_pct"] - pre["wasted_token_pct"], 2),
            "ghost_reduction_pct": rel_red(pre["ghost_turn_rate_pct"], post["ghost_turn_rate_pct"]),
            "dup_chip_reduction_pct": rel_red(pre["dup_chip_turn_rate_pct"], post["dup_chip_turn_rate_pct"]),
        }
        return {
            "cutoff_version": f"v{cutoff[0]}.{cutoff[1]}.{cutoff[2]}",
            "pre": pre,
            "post": post,
            "deltas": deltas,
        }

    @staticmethod
    def buildCauseRows(
        causes: Mapping[Tuple[str, str], Dict[str, int]], total_tokens: int
    ) -> List[Dict[str, Any]]:
        """Rank thrash and repair causes by descending wasted tokens."""
        ranked = sorted(
            causes.items(),
            key=lambda kv: (-kv[1]["tokens"], -kv[1]["turns"], kv[0][0], kv[0][1]),
        )
        cause_tok_sum = sum(v["tokens"] for _, v in ranked)
        running_tok = 0
        out: List[Dict[str, Any]] = []
        for (cat, sig), vals in ranked[:15]:
            running_tok += vals["tokens"]
            denom = float(max(1, cause_tok_sum))
            out.append({
                "category": cat,
                "signal": sig,
                "turns": vals["turns"],
                "tokens": vals["tokens"],
                "share_pct": round((vals["tokens"] * 100.0) / denom, 1) if cause_tok_sum > 0 else 0.0,
                "cum_pct": round((running_tok * 100.0) / denom, 1) if cause_tok_sum > 0 else 0.0,
                "total_token_pct": round((vals["tokens"] * 100.0) / float(max(1, total_tokens)), 2) if total_tokens > 0 else 0.0,
            })
        return out

    @classmethod
    def summarizeThrash(cls, rows: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
        """Aggregate sprint thrash counts, era scorecard, and Pareto rows."""
        totals = {k: sum(int(r.get(k) or 0) for r in rows) for k in cls.SUM_FIELDS}
        tot_turns = sum(int(r.get("active_turns") or 0) for r in rows)
        tot_tok = totals["total_tokens"]
        causes: Dict[Tuple[str, str], Dict[str, int]] = {}
        for row in rows:
            for item in row.get("causes") or ():
                key = (str(item.get("category") or ""), str(item.get("signal") or ""))
                if key[0] and key[1]:
                    b = causes.setdefault(key, {"turns": 0, "tokens": 0})
                    b["turns"] += int(item.get("turns") or 0)
                    b["tokens"] += int(item.get("tokens") or 0)
        offenders = [dict(r) for r in rows if int(r.get("wasted_repair_turns") or 0) > 0]
        offenders.sort(
            key=lambda r: (
                -int(r.get("wasted_repair_tokens") or 0),
                -int(r.get("pure_thrash_turns") or 0),
                str(r.get("sprint_id") or ""),
            )
        )
        denom = float(max(1, tot_tok))
        return {
            "sprint_count": len(rows),
            "thrash_sprint_count": sum(1 for r in rows if int(r.get("pure_thrash_turns") or 0) > 0),
            "wasted_sprint_count": len(offenders),
            "total_turns": tot_turns,
            **totals,
            "wasted_token_pct": round((totals["wasted_repair_tokens"] * 100.0) / denom, 2) if tot_tok > 0 else 0.0,
            "pure_thrash_token_pct": round((totals["pure_thrash_tokens"] * 100.0) / denom, 2) if tot_tok > 0 else 0.0,
            "era_comparison": cls.compareEras(rows),
            "pareto_causes": cls.buildCauseRows(causes, tot_tok),
            "top_sprints": offenders,
        }

    @classmethod
    def renderEraScorecard(cls, era_comp: Mapping[str, Any]) -> List[str]:
        """Render <=80-col pre- vs. post-v1.13.33 thrash comparison subtable."""
        pre = era_comp.get("pre") if isinstance(era_comp, Mapping) else None
        post = era_comp.get("post") if isinstance(era_comp, Mapping) else None
        deltas = era_comp.get("deltas") if isinstance(era_comp, Mapping) else None
        if not isinstance(pre, Mapping) or not isinstance(post, Mapping):
            return []
        cut = str(era_comp.get("cutoff_version") or cls.CUTOFF_LABEL)
        lines = [
            "",
            f"Pre- vs. Post-{cut} Era Thrash Scorecard:",
            f"{'Era' :13s} | {'Spr' :>3s} | {'Turn' :>4s} | {'Ghost t/%' :>12s} | "
            f"{'DupChip t/f/%' :>14s} | {'Pure%' :>6s} | {'Waste%' :>6s}",
            "--------------+-----+------+--------------+----------------+--------+-------",
        ]
        for c in (pre, post):
            sp_s = str(min(999, int(c.get("sprint_count") or 0)))
            tr_s = str(min(9999, int(c.get("active_turns") or 0)))
            gh_s = f"{int(c.get('ghost_repair_turns') or 0)} ({float(c.get('ghost_turn_rate_pct') or 0.0) :.1f}%)"
            dc_s = (
                f"{int(c.get('dup_chip_turns') or 0)}/{int(c.get('dup_chip_count') or 0)} "
                f"({float(c.get('dup_chip_turn_rate_pct') or 0.0) :.1f}%)"
            )
            pu_s = f"{float(c.get('pure_thrash_token_pct') or 0.0) :5.1f}%"
            wa_s = f"{float(c.get('wasted_token_pct') or 0.0) :5.1f}%"
            lines.append(
                f"{str(c.get('era') or '')[:13] :13s} | {sp_s :>3s} | {tr_s :>4s} | "
                f"{gh_s[:12] :>12s} | {dc_s[:14] :>14s} | {pu_s :>6s} | {wa_s :>6s}"
            )
        if isinstance(deltas, Mapping):
            d_gh = f"{float(deltas.get('ghost_turn_rate_delta_pct') or 0.0) :+.1f}pp"
            d_dc = f"{float(deltas.get('dup_chip_turn_rate_delta_pct') or 0.0) :+.1f}pp"
            d_pu = f"{float(deltas.get('pure_thrash_token_pct_delta') or 0.0) :+5.1f}%"
            d_wa = f"{float(deltas.get('wasted_token_pct_delta') or 0.0) :+5.1f}%"
            lines.append(
                f"{'Delta (Post)' :13s} | {'--' :>3s} | {'--' :>4s} | "
                f"{d_gh[:12] :>12s} | {d_dc[:14] :>14s} | {d_pu :>6s} | {d_wa :>6s}"
            )
        return lines

    @classmethod
    def renderTopSprints(cls, top_rows: Sequence[Mapping[str, Any]]) -> List[str]:
        """Render <=80-column top offending sprints subtable lines."""
        if not top_rows:
            return []
        lines = [
            "",
            "Sprint ID        | Chat     | Ghst | Chip | Err | Rep | WasteTok | Waste%",
            "-----------------+----------+------+------+-----+-----+----------+-------",
        ]
        for r in top_rows:
            wt = cls.fmtTok(int(r.get("wasted_repair_tokens") or 0))
            wp = f"{float(r.get('wasted_token_pct') or 0.0) :5.1f}%"
            lines.append(
                f"{str(r.get('sprint_id') or '')[:16] :16s} | "
                f"{str(r.get('chat_id') or '')[:8] :8s} | "
                f"{int(r.get('ghost_repair_turns') or 0) :4d} | "
                f"{int(r.get('dup_chip_turns') or 0) :4d} | "
                f"{int(r.get('canned_error_turns') or 0) :3d} | "
                f"{int(r.get('std_repair_turns') or 0) :3d} | "
                f"{wt :>8s} | {wp :>6s}"
            )
        return lines

    @classmethod
    def renderPareto(
        cls, summary: Mapping[str, Any], top_n: int = 8, elapsed_ms: Optional[float] = None
    ) -> str:
        """Render <=80-col zero-backtick Thrash Pareto and Era Scorecard."""
        sp_n = int(summary.get("sprint_count") or 0)
        th_n = int(summary.get("thrash_sprint_count") or 0)
        w_tok = cls.fmtTok(int(summary.get("wasted_repair_tokens") or 0))
        t_tok = cls.fmtTok(int(summary.get("total_tokens") or 0))
        w_pct = float(summary.get("wasted_token_pct") or 0.0)
        ms_sfx = f" | {elapsed_ms :.1f}ms" if elapsed_ms is not None else ""
        lines: List[str] = [
            "# Sprint Thrash & Wasted Repair Pareto",
            "",
            f"- Sprints: {sp_n} (Thrash: {th_n}) | Waste: {w_tok}/{t_tok} tok ({w_pct :.1f}%){ms_sfx}",
            f"- Ghost: {int(summary.get('ghost_repair_turns') or 0)}t | "
            f"DupChip: {int(summary.get('dup_chip_turns') or 0)}t/"
            f"{int(summary.get('dup_chip_count') or 0)}f | "
            f"CannedErr: {int(summary.get('canned_error_turns') or 0)}t | "
            f"StdRep: {int(summary.get('std_repair_turns') or 0)}t",
            "",
            "Category     | Signal / Subtype         | Turns | WasteTok |  Share | Cum%",
            "-------------+--------------------------+-------+----------+--------+-----",
        ]
        causes = list(summary.get("pareto_causes") or ())
        if not causes:
            lines.append("CLEAN        | Zero thrash or repairs   |     0 |        0 |   0.0% |   0%")
        for c in causes:
            sh = f"{float(c['share_pct']) :5.1f}%"
            cm = f"{float(c['cum_pct']) :3.0f}%"
            wt = cls.fmtTok(int(c["tokens"]))
            lines.append(
                f"{str(c['category'])[:12] :12s} | {str(c['signal'])[:24] :24s} | "
                f"{int(c['turns']) :5d} | {wt :>8s} | {sh :>6s} | {cm :>4s}"
            )
        era_comp = summary.get("era_comparison")
        if isinstance(era_comp, Mapping):
            lines.extend(cls.renderEraScorecard(era_comp))
        top_rows = list(summary.get("top_sprints") or ())[:max(0, int(top_n))]
        lines.extend(cls.renderTopSprints(top_rows))
        clean = [
            ln.replace("\x60", "").replace("\x24", "USD ").replace("\u2014", "--")[:80]
            for ln in lines
        ]
        return "\n".join(clean) + "\n"


def _bindEraScorerAliases() -> None:
    """Bind legacy snake_case method descriptors onto ThrashEraScorer."""
    for alias, target in (
        ("fmt_tok", "fmtTok"),
        ("parse_semver", "parseSemver"),
        ("classify_era", "classifyEra"),
        ("resolve_version", "resolveVersion"),
        ("enrich_targets", "enrichTargets"),
        ("score_cohort", "scoreCohort"),
        ("compare_eras", "compareEras"),
        ("build_cause_rows", "buildCauseRows"),
        ("summarize_thrash", "summarizeThrash"),
        ("render_era_scorecard", "renderEraScorecard"),
        ("render_top_sprints", "renderTopSprints"),
        ("render_pareto", "renderPareto"),
    ):
        setattr(ThrashEraScorer, alias, ThrashEraScorer.__dict__[target])


_bindEraScorerAliases()
