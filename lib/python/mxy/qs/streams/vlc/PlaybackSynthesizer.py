"""Per-pid VLC playhead state machine and Tier-2 watch session synthesizer."""

import hashlib
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from .VlcLogReader import VlcLogReader


class PlaybackSynthesizer:
    """Synthesizes vlc_watch_session intervals and vlc_action events per pid."""

    KIND_SESSION = "vlc_watch_session"
    KIND_ACTION = "vlc_action"
    DEFAULT_IDLE_CAP_SEC = 1800.0
    DEFAULT_RATE = 1.0
    MIN_RATE = 0.25
    MAX_RATE = 8.0
    _QUIT_CMDS = frozenset({"quit", "shutdown", "stop"})

    @staticmethod
    def mergeIntervals(
        intervals: Sequence[Tuple[float, float]],
    ) -> Tuple[List[Tuple[float, float]], float]:
        """Merge overlapping [start, end] spans and return (merged, total_sec)."""
        clean = sorted(
            (float(a), float(b))
            for a, b in intervals
            if float(b) > float(a)
        )
        if not clean:
            return [], 0.0
        merged: List[Tuple[float, float]] = [clean[0]]
        for start_s, end_s in clean[1:]:
            prev_a, prev_b = merged[-1]
            if start_s <= prev_b:
                merged[-1] = (prev_a, max(prev_b, end_s))
            else:
                merged.append((start_s, end_s))
        total = sum(b - a for a, b in merged)
        return merged, round(total, 3)

    @staticmethod
    def _clampPlayhead(pos: float, duration_sec: int) -> float:
        """Clamp playhead seconds to >= 0 and <= duration_sec when known."""
        clamped = max(0.0, float(pos))
        if duration_sec > 0:
            return min(float(duration_sec), clamped)
        return clamped

    @classmethod
    def _sessionEventId(
        cls,
        host: str,
        pid: int,
        start_ms: int,
        media_url: str,
        start_eid: str,
    ) -> str:
        """Derive stable session event_id so extended sessions upsert cleanly."""
        raw = f"session\x00{host}\x00{pid}\x00{start_ms}\x00{media_url}\x00{start_eid}"
        sha = hashlib.sha256(raw.encode("utf-8")).hexdigest()
        return f"vlc_sess:{sha[:16]}"

    @classmethod
    def _openSession(
        cls, rec: Mapping[str, Any], rate: float
    ) -> Dict[str, Any]:
        """Initialize an active per-pid playback session from a start record."""
        host = str(rec.get("host") or VlcLogReader.DEFAULT_HOST)
        pid = int(rec.get("pid") or 0)
        start_ms = int(rec.get("timestamp_epoch_ms") or 0)
        media_url = str(rec.get("media_url") or "?")
        start_eid = str(rec.get("event_id") or "")
        return {
            "event_id": cls._sessionEventId(
                host, pid, start_ms, media_url, start_eid
            ),
            "host": host,
            "pid": pid,
            "start_epoch_ms": start_ms,
            "last_epoch_ms": start_ms,
            "date_ymd": str(rec.get("date_ymd") or ""),
            "local_ts": str(rec.get("local_ts") or ""),
            "tz_assumed": str(rec.get("tz_assumed") or ""),
            "media_url": media_url,
            "media_path": str(rec.get("media_path") or ""),
            "media_dir": str(rec.get("media_dir") or ""),
            "media_name": str(rec.get("media_name") or ""),
            "duration_sec": int(rec.get("duration_sec") or -1),
            "playing": True,
            "playhead_sec": 0.0,
            "rate": max(cls.MIN_RATE, min(cls.MAX_RATE, float(rate))),
            "dwell_sec": 0.0,
            "paused_sec": 0.0,
            "intervals": [],
            "skipped_sec": 0.0,
            "rewound_sec": 0.0,
            "seek_count": 0,
            "pause_count": 0,
            "action_count": 1,
            "was_capped": False,
            "source_file": str(rec.get("source_file") or ""),
        }

    @classmethod
    def _advancePlaying(cls, sess: Dict[str, Any], wall_dt: float) -> float:
        """Advance playing session by up to wall_dt; return played wall seconds."""
        if wall_dt <= 0.0:
            return 0.0
        start_pos = float(sess["playhead_sec"])
        rate = float(sess["rate"])
        dur = int(sess["duration_sec"])
        if dur > 0:
            rem_media = max(0.0, float(dur) - start_pos)
            rem_wall = rem_media / rate if rate > 0 else 0.0
            play_wall = min(wall_dt, rem_wall)
            end_pos = min(float(dur), start_pos + play_wall * rate)
        else:
            play_wall = wall_dt
            end_pos = start_pos + play_wall * rate
        if play_wall > 0.0:
            sess["dwell_sec"] = float(sess["dwell_sec"]) + play_wall
            if end_pos > start_pos:
                sess["intervals"].append((start_pos, end_pos))
            sess["playhead_sec"] = end_pos
        return play_wall

    @classmethod
    def _finalizeSession(
        cls,
        sess: Mapping[str, Any],
        end_ms: int,
        close_reason: str,
    ) -> Dict[str, Any]:
        """Materialize one finalized vlc_watch_session dictionary."""
        start_ms = int(sess["start_epoch_ms"])
        eff_end = max(start_ms, int(end_ms))
        _, unique_sec = cls.mergeIntervals(sess["intervals"])
        dur = int(sess["duration_sec"])
        dwell = round(float(sess["dwell_sec"]), 3)
        ratio = round(min(1.0, unique_sec / float(dur)), 4) if dur > 0 else 0.0
        sig = 60 if dwell >= 60.0 else 40
        return {
            "event_id": str(sess["event_id"]),
            "event_kind": cls.KIND_SESSION,
            "host": str(sess["host"]),
            "pid": int(sess["pid"]),
            "start_epoch_ms": start_ms,
            "end_epoch_ms": eff_end,
            "date_ymd": str(sess["date_ymd"]),
            "local_ts": str(sess["local_ts"]),
            "tz_assumed": str(sess["tz_assumed"]),
            "media_url": str(sess["media_url"]),
            "media_path": str(sess["media_path"]),
            "media_dir": str(sess["media_dir"]),
            "media_name": str(sess["media_name"]),
            "duration_sec": dur,
            "dwell_sec": dwell,
            "paused_sec": round(float(sess["paused_sec"]), 3),
            "unique_coverage_sec": unique_sec,
            "skipped_sec": round(float(sess["skipped_sec"]), 3),
            "rewound_sec": round(float(sess["rewound_sec"]), 3),
            "seek_count": int(sess["seek_count"]),
            "pause_count": int(sess["pause_count"]),
            "action_count": int(sess["action_count"]),
            "completion_ratio": ratio,
            "rate": round(float(sess["rate"]), 3),
            "final_playhead_sec": round(float(sess["playhead_sec"]), 3),
            "close_reason": str(close_reason),
            "was_capped": bool(sess["was_capped"]),
            "source_file": str(sess["source_file"]),
            "significance": sig,
        }

    @classmethod
    def _advanceOrCap(
        cls,
        state: Dict[str, Any],
        ts_ms: int,
        idle_cap_sec: float,
        out_events: List[Dict[str, Any]],
    ) -> None:
        """Advance active session to ts_ms or close it if idle_cap_sec exceeded."""
        sess = state.get("active")
        if sess is None:
            return
        wall_dt = max(0.0, (ts_ms - int(sess["last_epoch_ms"])) / 1000.0)
        if wall_dt > idle_cap_sec:
            if sess["playing"]:
                play_wall = cls._advancePlaying(sess, idle_cap_sec)
                end_ms = int(sess["last_epoch_ms"]) + int(round(play_wall * 1000.0))
                sess["was_capped"] = (
                    int(sess["duration_sec"]) <= 0
                    or play_wall >= idle_cap_sec - 1e-6
                )
            else:
                sess["paused_sec"] = float(sess["paused_sec"]) + idle_cap_sec
                end_ms = int(sess["last_epoch_ms"]) + int(round(idle_cap_sec * 1000.0))
                sess["was_capped"] = True
            out_events.append(cls._finalizeSession(sess, end_ms, "idle_cap"))
            state["active"] = None
            return
        if sess["playing"]:
            cls._advancePlaying(sess, wall_dt)
        else:
            sess["paused_sec"] = float(sess["paused_sec"]) + wall_dt
        sess["last_epoch_ms"] = ts_ms

    @classmethod
    def _applySimple(
        cls,
        state: Dict[str, Any],
        rec: Mapping[str, Any],
        ts_ms: int,
        out_events: List[Dict[str, Any]],
    ) -> None:
        """Apply a simple single-char VLC command to active pid state."""
        cmd_name = str(rec.get("vlc_cmd_name") or "").strip().lower()
        cmd_arg = str(rec.get("vlc_cmd_arg") or "").strip()
        sess = state.get("active")
        if cmd_name == "rate":
            try:
                val = float(cmd_arg)
            except ValueError:
                val = 0.0
            if val > 0:
                clamped = max(cls.MIN_RATE, min(cls.MAX_RATE, val))
                state["rate"] = clamped
                if sess is not None:
                    sess["rate"] = clamped
        elif cmd_name == "normal":
            state["rate"] = cls.DEFAULT_RATE
            if sess is not None:
                sess["rate"] = cls.DEFAULT_RATE
        elif cmd_name in ("faster", "slower"):
            factor = 1.25 if cmd_name == "faster" else 0.8
            nxt = max(cls.MIN_RATE, min(cls.MAX_RATE, float(state["rate"]) * factor))
            state["rate"] = nxt
            if sess is not None:
                sess["rate"] = nxt

        if sess is None:
            return
        sess["action_count"] = int(sess["action_count"]) + 1
        if cmd_name == "pause":
            if sess["playing"]:
                sess["playing"] = False
                sess["pause_count"] = int(sess["pause_count"]) + 1
            else:
                sess["playing"] = True
        elif cmd_name == "play":
            sess["playing"] = True
        elif cmd_name in cls._QUIT_CMDS:
            reason = "stop" if cmd_name == "stop" else "quit"
            out_events.append(cls._finalizeSession(sess, ts_ms, reason))
            state["active"] = None

    @classmethod
    def _applySeek(
        cls, sess: Dict[str, Any], rec: Mapping[str, Any], kind: str
    ) -> None:
        """Apply percent_jump or special relative jump to active session."""
        dur = int(sess["duration_sec"])
        sess["action_count"] = int(sess["action_count"]) + 1
        if kind == VlcLogReader.KIND_PERCENT_JUMP:
            from_s = float(rec.get("from_sec") or 0)
            to_s = float(rec.get("to_sec") or 0)
            delta = to_s - from_s
            sess["playhead_sec"] = cls._clampPlayhead(to_s, dur)
        else:
            old_pos = float(sess["playhead_sec"])
            raw_delta = float(rec.get("jump_delta_sec") or 0)
            new_pos = cls._clampPlayhead(old_pos + raw_delta, dur)
            delta = new_pos - old_pos
            sess["playhead_sec"] = new_pos
        sess["seek_count"] = int(sess["seek_count"]) + 1
        if delta > 0:
            sess["skipped_sec"] = float(sess["skipped_sec"]) + delta
        elif delta < 0:
            sess["rewound_sec"] = float(sess["rewound_sec"]) + abs(delta)

    @classmethod
    def _buildActionEvent(
        cls,
        rec: Mapping[str, Any],
        sess: Optional[Mapping[str, Any]],
        rate: float,
    ) -> Dict[str, Any]:
        """Build one normalized point vlc_action dict with active media attrs."""
        ts_ms = int(rec.get("timestamp_epoch_ms") or 0)
        media_url = str(
            rec.get("media_url") or (sess["media_url"] if sess else "")
        )
        media_path = str(
            rec.get("media_path") or (sess["media_path"] if sess else "")
        )
        media_dir = str(
            rec.get("media_dir") or (sess["media_dir"] if sess else "")
        )
        media_name = str(
            rec.get("media_name") or (sess["media_name"] if sess else "")
        )
        dur = (
            int(rec["duration_sec"])
            if rec.get("duration_sec") is not None
            else (int(sess["duration_sec"]) if sess else -1)
        )
        return {
            "event_id": str(rec.get("event_id") or ""),
            "event_kind": cls.KIND_ACTION,
            "host": str(rec.get("host") or VlcLogReader.DEFAULT_HOST),
            "pid": int(rec.get("pid") or 0),
            "start_epoch_ms": ts_ms,
            "end_epoch_ms": ts_ms,
            "date_ymd": str(rec.get("date_ymd") or ""),
            "local_ts": str(rec.get("local_ts") or ""),
            "tz_assumed": str(rec.get("tz_assumed") or ""),
            "action_kind": str(rec.get("action_kind") or VlcLogReader.KIND_UNKNOWN),
            "raw_action": str(rec.get("raw_action") or ""),
            "media_url": media_url,
            "media_path": media_path,
            "media_dir": media_dir,
            "media_name": media_name,
            "session_id": str(sess["event_id"]) if sess else "",
            "key": str(rec.get("key") or ""),
            "vlc_cmd": str(rec.get("vlc_cmd") or ""),
            "special_cmd": str(rec.get("special_cmd") or ""),
            "jump_delta_sec": float(rec.get("jump_delta_sec") or 0.0),
            "duration_sec": dur,
            "playhead_sec": round(float(sess["playhead_sec"]), 3) if sess else 0.0,
            "rate": round(float(sess["rate"] if sess else rate), 3),
            "content_sha256": str(rec.get("content_sha256") or ""),
            "source_file": str(rec.get("source_file") or ""),
            "significance": 25,
        }

    @classmethod
    def _processRecord(
        cls,
        state: Dict[str, Any],
        rec: Mapping[str, Any],
        idle_cap_sec: float,
        out_events: List[Dict[str, Any]],
    ) -> None:
        """Advance state for one Tier-1 record and append session/action events."""
        ts_ms = int(rec.get("timestamp_epoch_ms") or 0)
        kind = str(rec.get("action_kind") or VlcLogReader.KIND_UNKNOWN)
        cls._advanceOrCap(state, ts_ms, idle_cap_sec, out_events)

        if kind == VlcLogReader.KIND_COMMAND:
            if state["active"] is not None:
                out_events.append(
                    cls._finalizeSession(state["active"], ts_ms, "command")
                )
                state["active"] = None
            raw_rate = rec.get("rate")
            state["rate"] = (
                float(raw_rate)
                if raw_rate is not None and float(raw_rate) > 0
                else cls.DEFAULT_RATE
            )
            out_events.append(cls._buildActionEvent(rec, None, state["rate"]))
            return

        if kind == VlcLogReader.KIND_START:
            if state["active"] is not None:
                out_events.append(
                    cls._finalizeSession(state["active"], ts_ms, "next_media")
                )
            state["active"] = cls._openSession(rec, float(state["rate"]))
            out_events.append(
                cls._buildActionEvent(rec, state["active"], state["rate"])
            )
            return

        sess_before = state.get("active")
        if kind == VlcLogReader.KIND_SIMPLE:
            cls._applySimple(state, rec, ts_ms, out_events)
            ref_sess = state.get("active") or sess_before
        elif kind == VlcLogReader.KIND_PERCENT_JUMP:
            if sess_before is not None:
                cls._applySeek(sess_before, rec, kind)
            ref_sess = sess_before
        elif kind == VlcLogReader.KIND_SPECIAL:
            if sess_before is not None:
                if rec.get("special_name") == "jump":
                    cls._applySeek(sess_before, rec, kind)
                else:
                    sess_before["action_count"] = int(sess_before["action_count"]) + 1
            ref_sess = sess_before
        else:
            ref_sess = sess_before

        out_events.append(cls._buildActionEvent(rec, ref_sess, float(state["rate"])))

    @classmethod
    def synthesize(
        cls,
        records: Iterable[Mapping[str, Any]],
        idle_cap_sec: float = DEFAULT_IDLE_CAP_SEC,
    ) -> List[Dict[str, Any]]:
        """Synthesize vlc_watch_session and vlc_action dicts from Tier-1 records."""
        eff_cap = max(1.0, float(idle_cap_sec))
        ordered = sorted(
            (dict(r) for r in records if int(r.get("timestamp_epoch_ms") or 0) > 0),
            key=lambda r: (
                int(r.get("timestamp_epoch_ms") or 0),
                int(r.get("line_number") or 0),
                str(r.get("event_id") or ""),
            ),
        )
        pid_states: Dict[Tuple[str, int], Dict[str, Any]] = {}
        out_events: List[Dict[str, Any]] = []
        for rec in ordered:
            key = (
                str(rec.get("host") or VlcLogReader.DEFAULT_HOST),
                int(rec.get("pid") or 0),
            )
            state = pid_states.setdefault(
                key, {"active": None, "rate": cls.DEFAULT_RATE}
            )
            cls._processRecord(state, rec, eff_cap, out_events)

        for state in pid_states.values():
            sess = state.get("active")
            if sess is not None:
                out_events.append(
                    cls._finalizeSession(sess, int(sess["last_epoch_ms"]), "eof")
                )

        out_events.sort(
            key=lambda e: (
                int(e.get("start_epoch_ms") or 0),
                0 if e.get("event_kind") == cls.KIND_SESSION else 1,
                str(e.get("event_id") or ""),
            )
        )
        return out_events

    @classmethod
    def summarizeSessions(
        cls,
        events: Sequence[Mapping[str, Any]],
        top_n: int = 10,
    ) -> Dict[str, Any]:
        """Compute dwell, coverage, seek, and top media/directory rollups."""
        sess_n = act_n = capped_n = seeks = 0
        dwell = unique = paused = skipped = rewound = 0.0
        ratios: List[float] = []
        hosts: Dict[str, Dict[str, Any]] = {}
        media_dwell: Dict[str, float] = {}
        dir_dwell: Dict[str, float] = {}

        for ev in events:
            kind = str(ev.get("event_kind") or "")
            if kind == cls.KIND_ACTION:
                act_n += 1
                continue
            if kind != cls.KIND_SESSION:
                continue
            sess_n += 1
            d_s = float(ev.get("dwell_sec") or 0.0)
            u_s = float(ev.get("unique_coverage_sec") or 0.0)
            dwell += d_s
            unique += u_s
            paused += float(ev.get("paused_sec") or 0.0)
            skipped += float(ev.get("skipped_sec") or 0.0)
            rewound += float(ev.get("rewound_sec") or 0.0)
            seeks += int(ev.get("seek_count") or 0)
            if ev.get("was_capped"):
                capped_n += 1
            if int(ev.get("duration_sec") or -1) > 0:
                ratios.append(float(ev.get("completion_ratio") or 0.0))

            h_name = str(ev.get("host") or VlcLogReader.DEFAULT_HOST)
            h_row = hosts.setdefault(
                h_name, {"sessions": 0, "dwell_sec": 0.0, "unique_coverage_sec": 0.0}
            )
            h_row["sessions"] += 1
            h_row["dwell_sec"] = round(h_row["dwell_sec"] + d_s, 3)
            h_row["unique_coverage_sec"] = round(
                h_row["unique_coverage_sec"] + u_s, 3
            )
            m_lbl = str(ev.get("media_name") or ev.get("media_path") or ev.get("media_url") or "")
            if m_lbl and m_lbl != "?":
                media_dwell[m_lbl] = round(media_dwell.get(m_lbl, 0.0) + d_s, 3)
            d_lbl = str(ev.get("media_dir") or "")
            if d_lbl:
                dir_dwell[d_lbl] = round(dir_dwell.get(d_lbl, 0.0) + d_s, 3)

        cap = max(1, int(top_n))
        return {
            "event_count": sess_n + act_n,
            "session_count": sess_n,
            "action_count": act_n,
            "capped_count": capped_n,
            "total_dwell_sec": round(dwell, 3),
            "total_unique_sec": round(unique, 3),
            "total_paused_sec": round(paused, 3),
            "total_skipped_sec": round(skipped, 3),
            "total_rewound_sec": round(rewound, 3),
            "total_seeks": seeks,
            "avg_completion": (
                round(sum(ratios) / len(ratios), 4) if ratios else 0.0
            ),
            "hosts": hosts,
            "top_media": [
                {"media": k, "dwell_sec": v}
                for k, v in sorted(media_dwell.items(), key=lambda p: (-p[1], p[0]))[:cap]
            ],
            "top_dirs": [
                {"media_dir": k, "dwell_sec": v}
                for k, v in sorted(dir_dwell.items(), key=lambda p: (-p[1], p[0]))[:cap]
            ],
        }
