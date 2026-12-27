"""Bounded Emacs buffer-switch and command focus dwell state machine."""

from collections import Counter
import datetime
import hashlib
import json
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from .EmacsLogReader import EmacsLogReader


class DwellSynthesizer:
    """Synthesizes non-overlapping bounded emacs_focus intervals and points."""

    DEFAULT_IDLE_CAP_SEC = 300.0
    KIND_FOCUS = "emacs_focus"
    SUBTYPE_DWELL = "dwell"
    SUBTYPE_POINT = "point"

    _EVENT_ORDER: Dict[str, int] = {
        EmacsLogReader.EVENT_SESSION_END: 0,
        EmacsLogReader.EVENT_IDLE_START: 1,
        EmacsLogReader.EVENT_FOCUS_OUT: 2,
        EmacsLogReader.EVENT_SESSION_START: 3,
        EmacsLogReader.EVENT_IDLE_END: 4,
        EmacsLogReader.EVENT_FOCUS_IN: 5,
        EmacsLogReader.EVENT_SWITCH: 6,
        EmacsLogReader.EVENT_COMMAND: 7,
    }

    @classmethod
    def _eventOrder(cls, event_type: str) -> int:
        """Return deterministic tie-breaker priority for equal-ms events."""
        return cls._EVENT_ORDER.get(str(event_type or ""), 9)

    @staticmethod
    def _msToDateYmd(ts_ms: int) -> str:
        """Convert UTC epoch milliseconds into YYYY-MM-DD date string."""
        if ts_ms <= 0:
            return ""
        dt = datetime.datetime.fromtimestamp(
            ts_ms / 1000.0, tz=datetime.timezone.utc
        )
        return dt.strftime("%Y-%m-%d")

    @staticmethod
    def _makeEventId(payload: Mapping[str, Any]) -> str:
        """Compute deterministic 24-hex event_id from canonical focus fields."""
        blob = json.dumps(payload, sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:24]

    @classmethod
    def dedupRecords(
        cls, records: Iterable[Mapping[str, Any]]
    ) -> List[Dict[str, Any]]:
        """Deduplicate and chronologically sort scrubbed Emacs log records."""
        seen_shas = set()
        seen_keys = set()
        kept: List[Dict[str, Any]] = []
        for raw in records:
            ts_ms = int(raw.get("timestamp_epoch_ms") or 0)
            if ts_ms <= 0:
                continue
            sha = str(raw.get("content_sha256") or "")
            host = str(raw.get("host") or "local").strip().lower() or "local"
            sess = str(raw.get("session_id") or "default").strip() or "default"
            ev_type = EmacsLogReader.normEvent(raw.get("event_type"))
            buf = str(raw.get("buffer") or "")
            cmd = str(raw.get("command") or "")
            fpath = str(raw.get("file_path") or "")
            cwd = str(raw.get("cwd") or "")
            key = (host, sess, ts_ms, ev_type, buf, cmd, fpath, cwd)
            if (sha and sha in seen_shas) or key in seen_keys:
                continue
            if sha:
                seen_shas.add(sha)
            seen_keys.add(key)
            rec = dict(raw)
            rec["timestamp_epoch_ms"] = ts_ms
            rec["host"] = host
            rec["session_id"] = sess
            rec["event_type"] = ev_type
            kept.append(rec)

        kept.sort(
            key=lambda r: (
                int(r["timestamp_epoch_ms"]),
                cls._eventOrder(str(r["event_type"])),
                str(r.get("host") or ""),
                str(r.get("session_id") or ""),
                str(r.get("content_sha256") or ""),
            )
        )
        return kept

    @classmethod
    def _buildInterval(
        cls,
        state: Mapping[str, Any],
        end_ms: int,
        idle_cap_sec: float,
        was_capped: bool,
    ) -> Dict[str, Any]:
        """Build a normalized bounded emacs_focus interval dictionary."""
        rec = state["rec"]
        start_ms = int(state["start_ms"])
        eff_end = max(start_ms, int(end_ms))
        dur_sec = round((eff_end - start_ms) / 1000.0, 3)
        cmd_counts: Counter[str] = state["commands"]
        top_cmds = [c for c, _n in cmd_counts.most_common(5)]
        eid = cls._makeEventId(
            {
                "kind": cls.KIND_FOCUS,
                "subtype": cls.SUBTYPE_DWELL,
                "host": rec["host"],
                "session_id": rec["session_id"],
                "start_ms": start_ms,
                "end_ms": eff_end,
                "buffer": rec.get("buffer") or "",
                "target_kind": rec.get("target_kind") or "",
                "file_path": rec.get("file_path") or "",
                "cwd": rec.get("cwd") or "",
                "sha": rec.get("content_sha256") or "",
            }
        )
        return {
            "event_id": eid,
            "event_kind": cls.KIND_FOCUS,
            "event_subtype": cls.SUBTYPE_DWELL,
            "is_interval": True,
            "start_epoch_ms": start_ms,
            "end_epoch_ms": eff_end,
            "date_ymd": str(rec.get("date_ymd") or cls._msToDateYmd(start_ms)),
            "local_ts": str(rec.get("local_ts") or ""),
            "tz_assumed": str(rec.get("tz_assumed") or ""),
            "duration_sec": dur_sec,
            "idle_cap_sec": round(float(idle_cap_sec), 3),
            "was_capped": bool(was_capped),
            "host": rec["host"],
            "session_id": rec["session_id"],
            "pid": rec.get("pid"),
            "buffer": str(rec.get("buffer") or ""),
            "target_kind": str(rec.get("target_kind") or ""),
            "file_path": str(rec.get("file_path") or ""),
            "cwd": str(rec.get("cwd") or ""),
            "project": str(rec.get("project") or "unknown"),
            "major_mode": str(rec.get("major_mode") or "fundamental-mode"),
            "category": str(rec.get("category") or "other"),
            "significance": int(rec.get("significance") or 40),
            "command": str(rec.get("command") or ""),
            "command_count": int(state["cmd_count"]),
            "top_commands": top_cmds,
            "edit_ticks": int(state.get("edit_ticks") or 0),
            "org_heading": str(rec.get("org_heading") or ""),
            "tramp_method": str(rec.get("tramp_method") or ""),
            "tramp_host": str(rec.get("tramp_host") or ""),
            "tramp_user": str(rec.get("tramp_user") or ""),
            "format_kind": str(rec.get("format_kind") or "metaqs"),
            "content_sha256": str(rec.get("content_sha256") or ""),
            "source_file": str(rec.get("source_file") or ""),
            "redacted_count": int(state["redacted_count"]),
            "redacted_categories": sorted(state["redacted_cats"]),
        }

    @classmethod
    def _buildPoint(
        cls,
        rec: Mapping[str, Any],
        subtype: str,
        idle_cap_sec: float,
        edit_ticks: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Build a duration-0 emacs_focus point dictionary for commands/bounds."""
        ts_ms = int(rec["timestamp_epoch_ms"])
        eid = cls._makeEventId(
            {
                "kind": cls.KIND_FOCUS,
                "subtype": subtype,
                "host": rec["host"],
                "session_id": rec["session_id"],
                "ts_ms": ts_ms,
                "buffer": rec.get("buffer") or "",
                "target_kind": rec.get("target_kind") or "",
                "cwd": rec.get("cwd") or "",
                "command": rec.get("command") or "",
                "sha": rec.get("content_sha256") or "",
            }
        )
        cmd_str = str(rec.get("command") or "")
        eff_ticks = (
            max(0, int(edit_ticks))
            if edit_ticks is not None
            else max(0, int(rec.get("edit_ticks") or 0))
        )
        return {
            "event_id": eid,
            "event_kind": cls.KIND_FOCUS,
            "event_subtype": subtype,
            "is_interval": False,
            "start_epoch_ms": ts_ms,
            "end_epoch_ms": ts_ms,
            "date_ymd": str(rec.get("date_ymd") or cls._msToDateYmd(ts_ms)),
            "local_ts": str(rec.get("local_ts") or ""),
            "tz_assumed": str(rec.get("tz_assumed") or ""),
            "duration_sec": 0.0,
            "idle_cap_sec": round(float(idle_cap_sec), 3),
            "was_capped": False,
            "host": rec["host"],
            "session_id": rec["session_id"],
            "pid": rec.get("pid"),
            "buffer": str(rec.get("buffer") or ""),
            "target_kind": str(rec.get("target_kind") or ""),
            "file_path": str(rec.get("file_path") or ""),
            "cwd": str(rec.get("cwd") or ""),
            "project": str(rec.get("project") or "unknown"),
            "major_mode": str(rec.get("major_mode") or "fundamental-mode"),
            "category": str(rec.get("category") or "other"),
            "significance": int(rec.get("significance") or 40),
            "command": cmd_str,
            "command_count": 1 if cmd_str else 0,
            "top_commands": [cmd_str] if cmd_str else [],
            "edit_ticks": eff_ticks,
            "org_heading": str(rec.get("org_heading") or ""),
            "tramp_method": str(rec.get("tramp_method") or ""),
            "tramp_host": str(rec.get("tramp_host") or ""),
            "tramp_user": str(rec.get("tramp_user") or ""),
            "format_kind": str(rec.get("format_kind") or "metaqs"),
            "content_sha256": str(rec.get("content_sha256") or ""),
            "source_file": str(rec.get("source_file") or ""),
            "redacted_count": int(rec.get("redacted_count") or 0),
            "redacted_categories": list(rec.get("redacted_categories") or ()),
        }

    @classmethod
    def _closeActive(
        cls,
        state: Dict[str, Any],
        target_end_ms: int,
        cap_ms: int,
        idle_cap_sec: float,
    ) -> Tuple[Optional[Dict[str, Any]], int]:
        """Close active dwell state at min(target_end_ms, start + cap_ms)."""
        start_ms = int(state["start_ms"])
        raw_delta = max(0, int(target_end_ms) - start_ms)
        was_capped = raw_delta > cap_ms
        eff_end = start_ms + min(raw_delta, cap_ms)
        if eff_end > start_ms:
            ev = cls._buildInterval(state, eff_end, idle_cap_sec, was_capped)
            return ev, eff_end
        ticks = int(state.get("edit_ticks") or 0)
        if state.get("opened_by_resume") and ticks == 0:
            return None, start_ms
        ev = cls._buildPoint(
            state["rec"], cls.SUBTYPE_POINT, idle_cap_sec, edit_ticks=ticks
        )
        return ev, start_ms

    @staticmethod
    def _openState(
        rec: Mapping[str, Any], start_ms: int, opened_by_resume: bool = False
    ) -> Dict[str, Any]:
        """Initialize mutable dwell tracking state for a new focus window."""
        cmds: Counter[str] = Counter()
        cmd = str(rec.get("command") or "")
        if cmd:
            cmds[cmd] += 1
        return {
            "rec": dict(rec),
            "start_ms": int(start_ms),
            "last_activity_ms": int(start_ms),
            "pid": rec.get("pid"),
            "commands": cmds,
            "cmd_count": 1 if cmd else 0,
            "edit_ticks": 0,
            "opened_by_resume": bool(opened_by_resume),
            "redacted_count": int(rec.get("redacted_count") or 0),
            "redacted_cats": set(rec.get("redacted_categories") or ()),
        }

    @staticmethod
    def _closeDeltaTicks(rec: Mapping[str, Any], is_switch: bool) -> int:
        """Extract switch-out or boundary-close edit_ticks delta from rec."""
        if is_switch:
            val = rec.get("prev_edit_ticks")
            if val is None and str(rec.get("format_kind") or "") == "metaqs_v2":
                val = rec.get("edit_ticks")
            return max(0, int(val)) if val is not None else 0
        val = (
            rec.get("edit_ticks")
            if rec.get("edit_ticks") is not None
            else rec.get("prev_edit_ticks")
        )
        return max(0, int(val)) if val is not None else 0

    @classmethod
    def _handleBoundary(
        cls,
        active: Optional[Dict[str, Any]],
        rec: Mapping[str, Any],
        cap_ms: int,
        idle_cap_sec: float,
        prev_end_ms: int,
        out: List[Dict[str, Any]],
    ) -> Tuple[Optional[Dict[str, Any]], int]:
        """Close or resume active dwell on idle, focus blur/in, or session bounds."""
        ts_ms = int(rec["timestamp_epoch_ms"])
        ev_type = str(rec["event_type"])
        close_at_ts = ev_type in (
            EmacsLogReader.EVENT_IDLE_START,
            EmacsLogReader.EVENT_FOCUS_OUT,
            EmacsLogReader.EVENT_SESSION_END,
        )
        absorbed = False
        if active is not None:
            if close_at_ts:
                active["edit_ticks"] = int(active.get("edit_ticks") or 0) + (
                    cls._closeDeltaTicks(rec, is_switch=False)
                )
                absorbed = True
            target_ms = ts_ms if close_at_ts else int(active["last_activity_ms"])
            closed, end_ms = cls._closeActive(active, target_ms, cap_ms, idle_cap_sec)
            if closed is not None:
                out.append(closed)
            prev_end_ms = max(prev_end_ms, end_ms)

        pt_ticks = 0 if absorbed else cls._closeDeltaTicks(rec, is_switch=False)
        out.append(cls._buildPoint(rec, ev_type, idle_cap_sec, edit_ticks=pt_ticks))

        should_resume = bool(rec.get("buffer")) and (
            ev_type == EmacsLogReader.EVENT_FOCUS_IN
            or (
                ev_type == EmacsLogReader.EVENT_IDLE_END
                and str(rec.get("format_kind") or "") == "metaqs_v2"
            )
        )
        if should_resume:
            return cls._openState(rec, max(ts_ms, prev_end_ms), opened_by_resume=True), prev_end_ms
        return None, prev_end_ms

    @classmethod
    def _handleCommand(
        cls,
        active: Optional[Dict[str, Any]],
        rec: Mapping[str, Any],
        cap_ms: int,
        idle_cap_sec: float,
        out: List[Dict[str, Any]],
    ) -> Tuple[Optional[Dict[str, Any]], int]:
        """Fold in-cap command into active dwell or emit standalone point."""
        ts_ms = int(rec["timestamp_epoch_ms"])
        if active is None:
            out.append(cls._buildPoint(rec, EmacsLogReader.EVENT_COMMAND, idle_cap_sec))
            return None, ts_ms

        delta = ts_ms - int(active["start_ms"])
        same_buf = (not rec.get("buffer")) or (
            str(rec.get("buffer")) == str(active["rec"].get("buffer") or "")
        )
        if 0 <= delta <= cap_ms and same_buf:
            cmd = str(rec.get("command") or "")
            if cmd:
                active["commands"][cmd] += 1
            active["cmd_count"] = int(active["cmd_count"]) + 1
            active["edit_ticks"] = int(active.get("edit_ticks") or 0) + max(
                0, int(rec.get("edit_ticks") or 0)
            )
            active["last_activity_ms"] = max(int(active["last_activity_ms"]), ts_ms)
            active["redacted_count"] = int(active["redacted_count"]) + int(
                rec.get("redacted_count") or 0
            )
            active["redacted_cats"].update(rec.get("redacted_categories") or ())
            return active, int(active["last_activity_ms"])

        closed_ev, end_ms = cls._closeActive(active, ts_ms, cap_ms, idle_cap_sec)
        if closed_ev is not None:
            out.append(closed_ev)
        out.append(cls._buildPoint(rec, EmacsLogReader.EVENT_COMMAND, idle_cap_sec))
        return None, end_ms

    @classmethod
    def _processSession(
        cls, records: Sequence[Mapping[str, Any]], idle_cap_sec: float
    ) -> List[Dict[str, Any]]:
        """Run bounded dwell state machine for one (host, session_id) stream."""
        cap_ms = max(1000, int(round(float(idle_cap_sec) * 1000.0)))
        out: List[Dict[str, Any]] = []
        active: Optional[Dict[str, Any]] = None
        prev_end_ms = 0

        for rec in records:
            ts_ms = int(rec["timestamp_epoch_ms"])
            ev_type = str(rec["event_type"])
            rec_pid = rec.get("pid")

            if (
                active is not None
                and active.get("pid") is not None
                and rec_pid is not None
                and int(rec_pid) != int(active["pid"])
            ):
                closed, end_ms = cls._closeActive(
                    active, int(active["last_activity_ms"]), cap_ms, idle_cap_sec
                )
                if closed is not None:
                    out.append(closed)
                prev_end_ms = max(prev_end_ms, end_ms)
                active = None

            if ev_type == EmacsLogReader.EVENT_SWITCH:
                if active is not None:
                    active["edit_ticks"] = int(active.get("edit_ticks") or 0) + (
                        cls._closeDeltaTicks(rec, is_switch=True)
                    )
                    closed, end_ms = cls._closeActive(
                        active, ts_ms, cap_ms, idle_cap_sec
                    )
                    if closed is not None:
                        out.append(closed)
                    prev_end_ms = max(prev_end_ms, end_ms)
                active = cls._openState(rec, max(ts_ms, prev_end_ms))
            elif ev_type == EmacsLogReader.EVENT_COMMAND:
                active, end_ms = cls._handleCommand(
                    active, rec, cap_ms, idle_cap_sec, out
                )
                if active is None:
                    prev_end_ms = max(prev_end_ms, end_ms)
            else:
                active, prev_end_ms = cls._handleBoundary(
                    active, rec, cap_ms, idle_cap_sec, prev_end_ms, out
                )

        if active is not None:
            closed, _end_ms = cls._closeActive(
                active, int(active["last_activity_ms"]), cap_ms, idle_cap_sec
            )
            if closed is not None:
                out.append(closed)
        return out

    @classmethod
    def clampIntervals(
        cls, events: Sequence[Mapping[str, Any]]
    ) -> List[Dict[str, Any]]:
        """Clamp overlapping same-host intervals monotonically per host."""
        ordered = sorted(
            (dict(e) for e in events),
            key=lambda e: (
                str(e.get("host") or "local"),
                int(e.get("start_epoch_ms") or 0),
                0 if e.get("is_interval") else 1,
                int(e.get("end_epoch_ms") or 0),
                str(e.get("event_id") or ""),
            ),
        )
        last_end_by_host: Dict[str, int] = {}
        clamped: List[Dict[str, Any]] = []
        for ev in ordered:
            if not ev.get("is_interval"):
                clamped.append(ev)
                continue
            host = str(ev.get("host") or "local")
            start_ms = int(ev.get("start_epoch_ms") or 0)
            end_ms = int(ev.get("end_epoch_ms") or start_ms)
            new_start = max(start_ms, last_end_by_host.get(host, 0))
            if new_start >= end_ms:
                ev["start_epoch_ms"] = end_ms
                ev["end_epoch_ms"] = end_ms
                ev["duration_sec"] = 0.0
                ev["is_interval"] = False
                ev["event_subtype"] = cls.SUBTYPE_POINT
                clamped.append(ev)
                continue
            if new_start != start_ms:
                ev["start_epoch_ms"] = new_start
                ev["duration_sec"] = round((end_ms - new_start) / 1000.0, 3)
                ev["date_ymd"] = cls._msToDateYmd(new_start)
                ev["event_id"] = cls._makeEventId(
                    {
                        "kind": cls.KIND_FOCUS,
                        "subtype": cls.SUBTYPE_DWELL,
                        "host": host,
                        "session_id": ev.get("session_id") or "default",
                        "start_ms": new_start,
                        "end_ms": end_ms,
                        "buffer": ev.get("buffer") or "",
                        "target_kind": ev.get("target_kind") or "",
                        "file_path": ev.get("file_path") or "",
                        "cwd": ev.get("cwd") or "",
                        "sha": ev.get("content_sha256") or "",
                    }
                )
            last_end_by_host[host] = end_ms
            clamped.append(ev)

        clamped.sort(
            key=lambda e: (
                int(e.get("start_epoch_ms") or 0),
                0 if e.get("is_interval") else 1,
                str(e.get("event_id") or ""),
            )
        )
        return clamped

    @classmethod
    def synthesize(
        cls,
        records: Iterable[Mapping[str, Any]],
        idle_cap_sec: float = DEFAULT_IDLE_CAP_SEC,
    ) -> List[Dict[str, Any]]:
        """Synthesize bounded, non-overlapping emacs_focus intervals and points."""
        eff_cap = max(1.0, float(idle_cap_sec))
        deduped = cls.dedupRecords(records)
        by_sess: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
        for rec in deduped:
            key = (str(rec["host"]), str(rec["session_id"]))
            by_sess.setdefault(key, []).append(rec)

        synthesized: List[Dict[str, Any]] = []
        for (_host, _sess), items in sorted(by_sess.items()):
            synthesized.extend(cls._processSession(items, eff_cap))
        return cls.clampIntervals(synthesized)

    @staticmethod
    def _topBuckets(
        sec_map: Mapping[str, float],
        cnt_map: Mapping[str, int],
        label_key: str,
        top_n: int,
    ) -> List[Dict[str, Any]]:
        """Rank rollup buckets by descending dwell seconds then event count."""
        ranked = sorted(
            set(sec_map.keys()) | set(cnt_map.keys()),
            key=lambda k: (-round(sec_map.get(k, 0.0), 3), -cnt_map.get(k, 0), k),
        )
        return [
            {
                label_key: key,
                "dwell_sec": round(sec_map.get(key, 0.0), 3),
                "events": int(cnt_map.get(key, 0)),
            }
            for key in ranked[: max(1, int(top_n))]
        ]

    @classmethod
    def summarizeDwell(
        cls,
        events: Sequence[Mapping[str, Any]],
        top_n: int = 10,
    ) -> Dict[str, Any]:
        """Aggregate dwell seconds, edit_ticks, and host/project/mode rollups."""
        total_sec = 0.0
        interval_cnt = point_cnt = capped_cnt = cmd_total = redacted_evs = total_ticks = 0
        proj_sec: Counter[str] = Counter()
        proj_cnt: Counter[str] = Counter()
        mode_sec: Counter[str] = Counter()
        mode_cnt: Counter[str] = Counter()
        file_sec: Counter[str] = Counter()
        file_cnt: Counter[str] = Counter()
        host_sec: Counter[str] = Counter()
        host_cnt: Counter[str] = Counter()

        for ev in events:
            dur = max(0.0, float(ev.get("duration_sec") or 0.0))
            total_sec += dur
            is_iv = bool(ev.get("is_interval")) or (
                int(ev.get("end_epoch_ms") or 0) > int(ev.get("start_epoch_ms") or 0)
            )
            interval_cnt += 1 if is_iv else 0
            point_cnt += 0 if is_iv else 1
            capped_cnt += 1 if ev.get("was_capped") else 0
            cmd_total += int(ev.get("command_count") or 0)
            total_ticks += max(0, int(ev.get("edit_ticks") or 0))
            redacted_evs += 1 if int(ev.get("redacted_count") or 0) > 0 else 0

            host = str(ev.get("host") or "local")
            proj = str(ev.get("project") or "unknown")
            mode = str(ev.get("major_mode") or "fundamental-mode")
            target = str(
                ev.get("file_path") or ev.get("cwd") or ev.get("buffer") or "unknown"
            )
            host_sec[host] += dur
            host_cnt[host] += 1
            proj_sec[proj] += dur
            proj_cnt[proj] += 1
            mode_sec[mode] += dur
            mode_cnt[mode] += 1
            file_sec[target] += dur
            file_cnt[target] += 1

        hosts_map = {
            h: {"dwell_sec": round(host_sec[h], 3), "events": int(host_cnt[h])}
            for h in sorted(set(host_sec.keys()) | set(host_cnt.keys()))
        }
        return {
            "event_count": len(events),
            "interval_count": interval_cnt,
            "point_count": point_cnt,
            "capped_count": capped_cnt,
            "command_count": cmd_total,
            "total_edit_ticks": total_ticks,
            "redacted_events": redacted_evs,
            "total_dwell_sec": round(total_sec, 3),
            "hosts": hosts_map,
            "top_hosts": cls._topBuckets(host_sec, host_cnt, "host", top_n),
            "top_projects": cls._topBuckets(proj_sec, proj_cnt, "project", top_n),
            "top_modes": cls._topBuckets(mode_sec, mode_cnt, "major_mode", top_n),
            "top_files": cls._topBuckets(file_sec, file_cnt, "file", top_n),
        }
