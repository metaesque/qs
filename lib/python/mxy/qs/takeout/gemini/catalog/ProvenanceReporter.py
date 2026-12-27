"""Three-source Takeout, Harvest, and Live chat provenance matrix reporter."""

import argparse
import datetime
import json
from pathlib import Path
import re
import time
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from .ArchetypeClassifier import ArchetypeClassifier
from .ChatCatalog import ChatCatalog
from .ChatSearcher import ChatSearcher
from .ChatSelector import ChatSelector
from .HeaderCache import HeaderCache
from .RawHeaderExtractor import RawHeaderExtractor
from mxy import qs  # ProviderSpec
from mxy.core import workspace  # AtomicFileWriter
from mxy.qs.takeout.gemini import model, store  # Turn, IntermediaryStore, ProvenanceStore


class ProvenanceReporter:
    """Computes T/H/L chat provenance aggregates and <=80-col turn tables."""

    SOURCE_TAKEOUT = model.Turn.CAPTURE_TAKEOUT
    SOURCE_HARVEST = model.Turn.CAPTURE_GEMX_HARVEST
    SOURCE_LIVE = model.Turn.CAPTURE_GEMX_LIVE
    COMBO_KEYS: Tuple[str, ...] = (
        "T-only", "H-only", "L-only", "T+H", "T+L", "H+L", "T+H+L",
    )

    @classmethod
    def normSource(cls, raw_source: Optional[str]) -> Optional[str]:
        """Normalize a raw capture_source token to canonical T, H, or L slug."""
        tok = str(raw_source or "").strip().lower()
        if tok in ("google_takeout", "takeout", "t"):
            return cls.SOURCE_TAKEOUT
        if tok in ("gemx_harvest", "harvest", "h"):
            return cls.SOURCE_HARVEST
        if tok in ("gemx_live", "live", "l"):
            return cls.SOURCE_LIVE
        return None

    @classmethod
    def comboLabel(cls, t_cnt: int, h_cnt: int, l_cnt: int) -> str:
        """Return canonical 3-source overlap label for (T, H, L) counts."""
        parts: List[str] = []
        if int(t_cnt) > 0:
            parts.append("T")
        if int(h_cnt) > 0:
            parts.append("H")
        if int(l_cnt) > 0:
            parts.append("L")
        if not parts:
            return "none"
        if len(parts) == 1:
            return f"{parts[0]}-only"
        return "+".join(parts)

    @classmethod
    def _recordRawTurn(
        cls,
        raw_turn: Mapping[str, Any],
        ord_idx: int,
        fallback_src: Optional[str],
        src_sets: Dict[str, Set[int]],
        obs_turns: List[Dict[str, Any]],
    ) -> None:
        """Extract source membership and timestamp telemetry from one raw turn."""
        t_idx = int(raw_turn.get("turn_index") or ord_idx)
        t_idx = t_idx if t_idx > 0 else ord_idx
        if raw_turn.get("snapshot_ids"):
            src_sets[cls.SOURCE_TAKEOUT].add(t_idx)
        ns = cls.normSource(raw_turn.get("capture_source")) or fallback_src
        if ns is not None:
            src_sets[ns].add(t_idx)
        ep = float(raw_turn.get("timestamp_epoch") or 0.0)
        ymd = str(raw_turn.get("date_ymd") or "")
        resp = raw_turn.get("response")
        tel = resp.get("telemetry") if isinstance(resp, Mapping) else None
        raw_mod = raw_turn.get("model_slug") or (
            tel.get("model_slug") if isinstance(tel, Mapping) else None
        )
        obs_turns.append({
            "turn_index": t_idx,
            "timestamp_epoch": ep,
            "date_ymd": ymd,
            "provider": raw_turn.get("provider"),
            "model_slug": raw_mod,
        })

    @classmethod
    def _scanAccountChat(
        cls,
        paths: Any,
        account: str,
        chat_id: str,
        src_sets: Dict[str, Set[int]],
        obs_turns: List[Dict[str, Any]],
    ) -> bool:
        """Populate per-source turn sets for one (account, chat_id) store pair."""
        prov_doc = store.ProvenanceStore(paths, account).loadProv(chat_id)
        has_prov = isinstance(prov_doc, Mapping)
        if has_prov:
            for pos, slot in enumerate(prov_doc.get("turns") or (), start=1):
                if not isinstance(slot, Mapping):
                    continue
                s_idx = int(slot.get("turn_index") or pos)
                s_idx = s_idx if s_idx > 0 else pos
                for sk, snap in (slot.get("sources") or {}).items():
                    ns = cls.normSource(sk)
                    if ns is not None and isinstance(snap, Mapping):
                        src_sets[ns].add(s_idx)
                        obs_turns.append({
                            "turn_index": s_idx,
                            "timestamp_epoch": float(snap.get("timestamp_epoch") or 0.0),
                            "date_ymd": str(snap.get("date_ymd") or ""),
                            "provider": snap.get("provider"),
                            "model_slug": snap.get("model_slug"),
                        })
        inter = store.IntermediaryStore(paths, account)
        c_path = (
            inter.chatPath(chat_id)
            if hasattr(inter, "chatPath")
            else inter.chatsDir() / chat_id[ : 2] / f"{chat_id}.json"
        )
        i_raw = RawHeaderExtractor.readJsonMapping(c_path) if c_path.is_file() else None
        if isinstance(i_raw, Mapping):
            i_def = cls.normSource(i_raw.get("capture_source")) or cls.SOURCE_TAKEOUT
            for pos, t_raw in enumerate(i_raw.get("turns") or (), start=1):
                if isinstance(t_raw, Mapping):
                    cls._recordRawTurn(t_raw, pos, i_def, src_sets, obs_turns)
        m_dir = paths.chatMirrorsDir(account) / chat_id
        t_root = m_dir / "turns"
        if t_root.is_dir():
            for pos, t_file in enumerate(sorted(t_root.glob("*/turn.json")), start=1):
                t_raw = RawHeaderExtractor.readJsonMapping(t_file)
                if isinstance(t_raw, Mapping):
                    d_num = int(t_file.parent.name) if t_file.parent.name.isdigit() else pos
                    cls._recordRawTurn(t_raw, d_num, cls.SOURCE_LIVE, src_sets, obs_turns)
        m_json = m_dir / "chat.json"
        m_raw = RawHeaderExtractor.readJsonMapping(m_json) if m_json.is_file() else None
        if isinstance(m_raw, Mapping):
            m_def = cls.normSource(m_raw.get("capture_source"))
            for pos, t_raw in enumerate(m_raw.get("turns") or (), start=1):
                if isinstance(t_raw, Mapping):
                    fb = None if has_prov else (m_def or cls.SOURCE_HARVEST)
                    cls._recordRawTurn(t_raw, pos, fb, src_sets, obs_turns)
        return has_prov

    @classmethod
    def inspectGroup(
        cls,
        paths: Any,
        chat_id: str,
        headers: Sequence[Mapping[str, Any]],
    ) -> Dict[str, Any]:
        """Inspect T/H/L turn counts and mismatch flags across header copies."""
        ordered = sorted(headers, key=ChatSelector.headerRankKey, reverse=True)
        lead = ordered[0]
        src_sets: Dict[str, Set[int]] = {
            cls.SOURCE_TAKEOUT: set(),
            cls.SOURCE_HARVEST: set(),
            cls.SOURCE_LIVE: set(),
        }
        obs_turns: List[Dict[str, Any]] = []
        has_prov = False
        seen_accts: List[str] = []
        for hdr in ordered:
            acct = str(hdr.get("account") or "").strip()
            if acct and acct not in seen_accts:
                seen_accts.append(acct)
                has_prov = cls._scanAccountChat(paths, acct, chat_id, src_sets, obs_turns) or has_prov
        if not any(src_sets.values()):
            fb_ns = cls.normSource(lead.get("capture_source"))
            fb_tc = max(0, int(lead.get("turn_count") or 0))
            if fb_ns is not None and fb_tc > 0:
                src_sets[fb_ns].update(range(1, fb_tc + 1))
        t_cnt = len(src_sets[cls.SOURCE_TAKEOUT])
        h_cnt = len(src_sets[cls.SOURCE_HARVEST])
        l_cnt = len(src_sets[cls.SOURCE_LIVE])
        union_cnt = len(
            src_sets[cls.SOURCE_TAKEOUT]
            | src_sets[cls.SOURCE_HARVEST]
            | src_sets[cls.SOURCE_LIVE]
        )
        hdr_max = max(int(h.get("turn_count") or 0) for h in ordered)
        m_cnt = max(hdr_max, union_cnt)
        present = [c for c in (t_cnt, h_cnt, l_cnt) if c > 0]
        has_delta = bool(
            len(set(present)) > 1
            or (present and any(c != m_cnt for c in present))
        )
        combo = cls.comboLabel(t_cnt, h_cnt, l_cnt)
        return {
            "chat_id": chat_id,
            "account": str(lead.get("account") or ""),
            "accounts": seen_accts,
            "provider": qs.ProviderSpec.normalize(lead.get("provider")),
            "archetype": str(lead.get("archetype") or "other"),
            "sprint_id": lead.get("sprint_id"),
            "title": str(lead.get("title") or ""),
            "date_ymd": str(lead.get("date_ymd") or "0000-00-00"),
            "first_date_ymd": str(lead.get("first_date_ymd") or "0000-00-00"),
            "sort_epoch": max(float(h.get("sort_epoch") or 0.0) for h in ordered),
            "json_mtime": max(float(h.get("json_mtime") or 0.0) for h in ordered),
            "takeout_turns": t_cnt,
            "harvest_turns": h_cnt,
            "live_turns": l_cnt,
            "merged_turns": m_cnt,
            "combo": combo,
            "source_count": len(present),
            "has_turn_delta": has_delta,
            "has_provenance_file": has_prov,
            "_obs_turns": obs_turns,
        }

    @classmethod
    def summarizeRows(cls, rows: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
        """Aggregate 7-way T/H/L overlap counts and turn-delta mismatches."""
        combos = {k: 0 for k in cls.COMBO_KEYS}
        t_tot = h_tot = l_tot = m_tot = delta_cnt = multi_cnt = 0
        for r in rows:
            cmb = str(r.get("combo") or "none")
            if cmb in combos:
                combos[cmb] += 1
            t_tot += int(r.get("takeout_turns") or 0)
            h_tot += int(r.get("harvest_turns") or 0)
            l_tot += int(r.get("live_turns") or 0)
            m_tot += int(r.get("merged_turns") or 0)
            if bool(r.get("has_turn_delta")):
                delta_cnt += 1
            if int(r.get("source_count") or 0) >= 2:
                multi_cnt += 1
        return {
            "chat_count": len(rows),
            "combos": combos,
            "t_only": combos["T-only"],
            "h_only": combos["H-only"],
            "l_only": combos["L-only"],
            "t_and_h": combos["T+H"],
            "t_and_l": combos["T+L"],
            "h_and_l": combos["H+L"],
            "t_h_l": combos["T+H+L"],
            "multi_source_chats": multi_cnt,
            "turn_delta_mismatches": delta_cnt,
            "turn_totals": {
                "takeout": t_tot, "harvest": h_tot, "live": l_tot, "merged": m_tot,
            },
        }

    @classmethod
    def _groupFilteredHeaders(
        cls,
        paths: Any,
        accounts: Sequence[str],
        dedup_cross: bool,
        clean_prov: str,
        cutoff: Optional[float] = None,
        title_rx: Optional[re.Pattern[str]] = None,
        clean_arch: Optional[str] = None,
        sprints_only: bool = False,
        query_rx: Optional[re.Pattern[str]] = None,
    ) -> List[Tuple[str, List[Dict[str, Any]]]]:
        """Filter warm headers and group cross-account duplicates by chat_id."""
        sprint_idx = ChatCatalog.loadSprintIndex(paths) if (sprints_only or query_rx) else None
        grouped: Dict[str, List[Dict[str, Any]]] = {}
        for hdr in HeaderCache.loadHeaders(paths, accounts, dedup_cross_account=False):
            h_prov = qs.ProviderSpec.normalize(hdr.get("provider"))
            if clean_prov != qs.ProviderSpec.FILTER_ALL and h_prov != clean_prov:
                continue
            if cutoff is not None and float(hdr.get("sort_epoch") or 0.0) < cutoff:
                continue
            if title_rx is not None and not title_rx.search(str(hdr.get("title") or "")):
                continue
            h_out = ChatCatalog._filterArchSprint(paths, hdr, clean_arch, sprints_only, sprint_idx)
            if h_out is None:
                continue
            h_out["provider"] = h_prov
            if query_rx is not None and not ChatSearcher.matchesChat(paths, h_out, query_rx):
                continue
            key = str(h_out["chat_id"]).lower() if dedup_cross else f"{h_out['account']}::{h_out['chat_id']}"
            grouped.setdefault(key, []).append(h_out)
        return [(grp[0]["chat_id"], grp) for grp in grouped.values()]

    @classmethod
    def analyzeCatalog(
        cls,
        paths: Any,
        account: Optional[str] = None,
        source: str = "all",
        recent_hours: Optional[float] = None,
        query_regex: Optional[str] = None,
        limit: Optional[int] = None,
        now_epoch: Optional[float] = None,
        title_regex: Optional[str] = None,
        archetype: Optional[str] = None,
        sprints_only: bool = False,
        provider: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Inspect 3-source chat provenance across the full filtered catalog."""
        clean_src = str(source or "all").strip().lower()
        if clean_src not in ChatCatalog.VALID_SOURCES:
            raise ValueError(f"Unknown source {source!r}; expected {ChatCatalog.VALID_SOURCES}.")
        clean_prov = qs.ProviderSpec.normFilter(provider)
        clean_arch = str(archetype).strip().lower() if (archetype and str(archetype).strip()) else None
        if clean_arch is not None and clean_arch not in ArchetypeClassifier.VALID_ARCHETYPES:
            raise ValueError(f"Unknown archetype {archetype!r}.")
        q_rx = re.compile(query_regex, re.IGNORECASE) if query_regex else None
        t_rx = re.compile(title_regex, re.IGNORECASE) if title_regex else None
        now_val = float(now_epoch) if now_epoch is not None else time.time()
        cutoff = (now_val - float(recent_hours) * 3600.0) if recent_hours is not None else None
        accounts = ChatCatalog.discoverAccounts(paths, account=account)
        groups = cls._groupFilteredHeaders(
            paths, accounts, dedup_cross=(account is None), clean_prov=clean_prov,
            cutoff=cutoff, title_rx=t_rx, clean_arch=clean_arch,
            sprints_only=sprints_only, query_rx=q_rx,
        )
        rows: List[Dict[str, Any]] = []
        for cid, grp in groups:
            row = cls.inspectGroup(paths, cid, grp)
            row.pop("_obs_turns", None)
            if clean_src == cls.SOURCE_TAKEOUT and row["takeout_turns"] <= 0:
                continue
            if clean_src == cls.SOURCE_HARVEST and row["harvest_turns"] <= 0:
                continue
            if clean_src == cls.SOURCE_LIVE and row["live_turns"] <= 0:
                continue
            rows.append(row)
        rows.sort(
            key=lambda r: (float(r["sort_epoch"]), float(r["json_mtime"]), str(r["date_ymd"]), str(r["chat_id"])),
            reverse=True,
        )
        summary = cls.summarizeRows(rows)
        shown = rows[ : int(limit)] if (limit is not None and int(limit) > 0) else rows
        return {
            "mode": "catalog_sources",
            "scope_label": "full catalog",
            "accounts": accounts,
            "provider": clean_prov,
            "total_matched": len(rows),
            "shown_count": len(shown),
            "summary": summary,
            "chats": shown,
        }

    @staticmethod
    def _obsInBounds(
        obs: Mapping[str, Any],
        bounds: Mapping[str, Any],
        clean_prov: str,
        want_mod: Optional[str],
        default_prov: str,
    ) -> bool:
        """Return True when one raw turn observation falls inside window bounds."""
        all_f = qs.ProviderSpec.FILTER_ALL
        if clean_prov != all_f:
            t_prov = qs.ProviderSpec.normalize(obs.get("provider") or default_prov)
            if t_prov != clean_prov:
                return False
        if want_mod and qs.ProviderSpec.normModelSlug(obs.get("model_slug")) != want_mod:
            return False
        ep = float(obs.get("timestamp_epoch") or 0.0)
        if ep <= 0.0:
            return False
        raw_ymd = str(obs.get("date_ymd") or "")
        eff_ymd = (
            raw_ymd
            if store.IntermediaryStore.isValidYmd(raw_ymd)
            else datetime.datetime.fromtimestamp(ep, tz=datetime.timezone.utc).strftime("%Y-%m-%d")
        )
        if bool(bounds.get("explicit_ymd")):
            return bool(bounds["start_ymd"] <= eff_ymd <= bounds["end_ymd"] and ep <= float(bounds["end_epoch"]))
        return bool(float(bounds["start_epoch"]) <= ep <= float(bounds["end_epoch"]))

    @classmethod
    def analyzeWindow(
        cls,
        paths: Any,
        bounds: Mapping[str, Any],
        account: Optional[str] = None,
        provider: Optional[str] = None,
        model_filter: Optional[str] = None,
        limit: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Inspect 3-source chat provenance across a rolling quota time window."""
        clean_prov = qs.ProviderSpec.normFilter(provider)
        want_mod = qs.ProviderSpec.normModelSlug(model_filter) if model_filter else None
        accounts = ChatCatalog.discoverAccounts(paths, account=account)
        s_buf = (datetime.date.fromisoformat(str(bounds["start_ymd"])) - datetime.timedelta(days=2)).isoformat()
        e_buf = (datetime.date.fromisoformat(str(bounds["end_ymd"])) + datetime.timedelta(days=2)).isoformat()
        grouped: Dict[str, List[Dict[str, Any]]] = {}
        for hdr in HeaderCache.loadHeaders(paths, accounts, dedup_cross_account=False):
            h_prov = qs.ProviderSpec.normalize(hdr.get("provider"))
            if clean_prov != qs.ProviderSpec.FILTER_ALL and h_prov != clean_prov:
                continue
            f_ymd, l_ymd = str(hdr.get("first_date_ymd") or ""), str(hdr.get("date_ymd") or "")
            if f_ymd not in ("", "0000-00-00") and l_ymd not in ("", "0000-00-00") and (l_ymd < s_buf or f_ymd > e_buf):
                continue
            key = str(hdr["chat_id"]).lower() if account is None else f"{hdr['account']}::{hdr['chat_id']}"
            grouped.setdefault(key, []).append(hdr)
        rows: List[Dict[str, Any]] = []
        for grp in grouped.values():
            cid = str(grp[0]["chat_id"])
            row = cls.inspectGroup(paths, cid, grp)
            obs_list = row.pop("_obs_turns", [])
            win_hits = [
                o for o in obs_list
                if cls._obsInBounds(o, bounds, clean_prov, want_mod, row["provider"])
            ]
            if win_hits:
                row["window_turns"] = len({int(o["turn_index"]) for o in win_hits})
                rows.append(row)
        rows.sort(
            key=lambda r: (float(r["sort_epoch"]), float(r["json_mtime"]), str(r["date_ymd"]), str(r["chat_id"])),
            reverse=True,
        )
        summary = cls.summarizeRows(rows)
        shown = rows[ : int(limit)] if (limit is not None and int(limit) > 0) else rows
        scope = f"{bounds['start_ymd']}..{bounds['end_ymd']} ({float(bounds['span_days']) :.1f}d)"
        return {
            "mode": "window_sources",
            "scope_label": scope,
            "bounds": dict(bounds),
            "accounts": accounts,
            "provider": clean_prov,
            "model_filter": want_mod,
            "total_matched": len(rows),
            "shown_count": len(shown),
            "summary": summary,
            "chats": shown,
        }

    @staticmethod
    def _cleanTitle(raw_title: Any, max_len: int = 16) -> str:
        """Sanitize title glyphs and truncate within max_len ASCII columns."""
        txt = " ".join(str(raw_title or "").split())
        txt = (
            txt.replace("\x60", "'")
            .replace("\x24", "USD ")
            .replace("\u2014", "-")
            .replace("\u2013", "-")
        ) or "Untitled"
        return txt if len(txt) <= max_len else (txt[ : max(1, max_len - 2)].rstrip() + "..")

    @classmethod
    def formatReport(cls, report: Mapping[str, Any]) -> str:
        """Render <=80-column zero-backtick 3-source provenance matrix."""
        rows = list(report.get("chats") or ())
        summary = report.get("summary") or cls.summarizeRows(rows)
        cmb = summary.get("combos") or {}
        accts = sorted({*(report.get("accounts") or ()), *(str(r.get("account") or "") for r in rows)} - {""})
        codes = HeaderCache.assignAccountCodes(accts)
        acct_txt = ", ".join(f"{codes[a]}={a}" for a in accts) if accts else "none"
        if len(acct_txt) > 34:
            acct_txt = acct_txt[ : 31].rstrip() + "..."
        tot_n = int(report.get("total_matched") or len(rows))
        shown_n = len(rows)
        cnt_lbl = f"{tot_n} chats" if shown_n == tot_n else f"{shown_n}/{tot_n} chats"
        scope = str(report.get("scope_label") or "catalog")
        tt = summary.get("turn_totals") or {}
        lines: List[str] = [
            f"=== QS 3-Source Provenance ({scope} | {cnt_lbl}) ==="[ : 80],
            f"  Accounts : {acct_txt} | T=Takeout H=Harvest L=Live"[ : 80],
            (
                f"  Single   : T-only={int(cmb.get('T-only', 0))} | "
                f"H-only={int(cmb.get('H-only', 0))} | L-only={int(cmb.get('L-only', 0))}"
            )[ : 80],
            (
                f"  Overlap  : T+H={int(cmb.get('T+H', 0))} | T+L={int(cmb.get('T+L', 0))} | "
                f"H+L={int(cmb.get('H+L', 0))} | T+H+L={int(cmb.get('T+H+L', 0))}"
            )[ : 80],
            (
                f"  Anomalies: turn-delta mismatches={int(summary.get('turn_delta_mismatches', 0))} | "
                f"Turns T/H/L/M={int(tt.get('takeout', 0))}/{int(tt.get('harvest', 0))}/"
                f"{int(tt.get('live', 0))}/{int(tt.get('merged', 0))}"
            )[ : 80],
            "",
            "Date       | Chat ID  | A | Combo |   T |   H |   L |   M | D | Title",
            "-----------+----------+---+-------+-----+-----+-----+-----+---+----------------",
        ]
        if not rows:
            lines.append("   (no matching chats in selected scope)")
        for r in rows:
            ymd = str(r.get("date_ymd") or "0000-00-00")[ : 10]
            cid8 = str(r.get("chat_id") or "")[ : 8]
            a_ch = codes.get(str(r.get("account") or ""), "?")
            c_lbl = str(r.get("combo") or "none")[ : 5]
            t_s = str(min(999, int(r.get("takeout_turns") or 0)))
            h_s = str(min(999, int(r.get("harvest_turns") or 0)))
            l_s = str(min(999, int(r.get("live_turns") or 0)))
            m_s = str(min(999, int(r.get("merged_turns") or 0)))
            d_ch = "!" if r.get("has_turn_delta") else "."
            ttl = cls._cleanTitle(r.get("title"), 15)
            lines.append(
                f"{ymd :10s} | {cid8 :8s} | {a_ch :1s} | {c_lbl :5s} | "
                f"{t_s :>3s} | {h_s :>3s} | {l_s :>3s} | {m_s :>3s} | {d_ch :1s} | {ttl}"
            )
        return "\n".join(
            ln.replace("\x60", "").replace("\x24", "USD ").replace("\u2014", "--")[ : 80]
            for ln in lines
        )

    @classmethod
    def runQuotaCli(
        cls,
        paths: Any,
        args: argparse.Namespace,
        clock_fn: Optional[Callable[[], float]],
        bounds_fn: Callable[..., Dict[str, Any]],
    ) -> int:
        """Execute qs_takeout.py quota --sources across rolling window bounds."""
        now_val = clock_fn() if clock_fn is not None else time.time()
        bounds = bounds_fn(
            since_ymd=getattr(args, "since", None),
            until_ymd=getattr(args, "until", None),
            days=getattr(args, "days", 14.0),
            now_epoch=now_val,
        )
        res = cls.analyzeWindow(
            paths=paths,
            bounds=bounds,
            account=getattr(args, "account", None),
            provider=getattr(args, "provider", None),
            model_filter=getattr(args, "model_filter", None),
            limit=getattr(args, "top_chats", None),
        )
        as_json = bool(getattr(args, "as_json", False))
        out_raw = getattr(args, "output", None)
        out_rel: Optional[str] = None
        if out_raw:
            out_p = Path(out_raw).expanduser().resolve()
            out_rel = paths.lexicalRel(out_p)
            res["output_rel_path"] = out_rel
            txt = json.dumps(res, indent=2, ensure_ascii=False) if as_json else cls.formatReport(res)
            workspace.AtomicFileWriter.write_text_atomic(out_p, txt + "\n")
        print(json.dumps(res, indent=2, ensure_ascii=False) if as_json else cls.formatReport(res))
        if out_rel is not None and not as_json:
            print(f"  Output: {out_rel}")
        return 0


def _bindProvRepAliases() -> None:
    """Bind legacy snake_case method descriptors onto ProvenanceReporter."""
    for alias, target in (
        ("norm_source", "normSource"),
        ("combo_label", "comboLabel"),
        ("inspect_group", "inspectGroup"),
        ("summarize_rows", "summarizeRows"),
        ("analyze_catalog", "analyzeCatalog"),
        ("analyze_window", "analyzeWindow"),
        ("format_report", "formatReport"),
        ("run_quota_cli", "runQuotaCli"),
    ):
        setattr(ProvenanceReporter, alias, ProvenanceReporter.__dict__[target])


_bindProvRepAliases()
