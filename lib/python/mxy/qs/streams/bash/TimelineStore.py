"""Tier-2 Bash QsEvent (.pbl.gz and .jsonl) timeline, session, and search store."""

import hashlib
from pathlib import Path
import re
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

from mxy.qs import proto, streams  # DayLedgerAdapter, EventSchema, BaseTimelineStore


class TimelineStore(streams.BaseTimelineStore):
    """Persists bash_command and bash_session QsEvents into Tier-2 daily ledgers."""

    STREAM_NAME = "bash"
    KIND_COMMAND = "bash_command"
    KIND_SESSION = "bash_session"
    DEFAULT_DAY_FORMAT = streams.BaseTimelineStore.FMT_BOTH
    DEFAULT_GAP_MINUTES = 30.0

    def __init__(
        self,
        paths: Any,
        scope: str = "",
        default_privacy_tier: str = "private",
        day_ledger: Optional[Any] = None,
        gap_minutes: float = DEFAULT_GAP_MINUTES,
        day_format: str = streams.BaseTimelineStore.FMT_BOTH,
        clock_fn: Optional[Callable[[], str]] = None,
        *,
        host: str = "",
        account: str = "",
    ) -> None:
        """Bind Paths, host/scope, DayLedgerAdapter, session gap, and format."""
        eff_scope = str(scope or host or account or "local").strip() or "local"
        super().__init__(
            paths=paths,
            scope=eff_scope,
            default_privacy_tier=default_privacy_tier,
            day_ledger=day_ledger,
            day_format=day_format,
            clock_fn=clock_fn,
        )
        self.gap_minutes: float = max(0.1, float(gap_minutes))

    @staticmethod
    def _buildCommandMeta(
        record: Mapping[str, Any],
        host: str,
        shell: str,
        cmd: str,
        dur_ms: Optional[int],
    ) -> Tuple[List[str], Dict[str, float], Dict[str, str]]:
        """Extract canonical tags, metrics, and attrs from one Bash record."""
        verb = str(record.get("primary_verb") or "").strip()
        subcmd = str(record.get("subcommand") or "").strip()
        category = str(record.get("category") or "other").strip() or "other"
        red_count = int(record.get("redacted_count") or 0)
        tags: List[str] = [category]
        if verb:
            tags.append(f"verb:{verb}")
        for flag_k, tag_lbl in (
            ("is_sudo", "sudo"),
            ("has_pipe", "pipe"),
            ("is_multiline", "multiline"),
        ):
            if record.get(flag_k):
                tags.append(tag_lbl)
        if red_count > 0:
            tags.append("redacted")

        exit_code = record.get("exit_code")
        metrics: Dict[str, float] = {
            "pipeline_len": float(record.get("pipeline_len") or 0),
            "command_chars": float(len(cmd)),
            "redacted_count": float(red_count),
        }
        if dur_ms is not None:
            metrics["duration_ms"] = float(dur_ms)
        if exit_code is not None:
            metrics["exit_code"] = float(exit_code)
            if int(exit_code) != 0:
                tags.append("failed")

        attrs: Dict[str, str] = {
            "host": host,
            "shell": shell,
            "terminal": shell,
            "local_ts": str(record.get("local_ts") or ""),
            "tz_assumed": str(record.get("tz_assumed") or ""),
            "initial_pwd": str(record.get("initial_pwd") or ""),
            "primary_verb": verb,
            "subcommand": subcmd,
            "category": category,
            "pipeline_verbs": ",".join(record.get("pipeline_verbs") or ()),
            "content_sha256": str(record.get("content_sha256") or ""),
            "format_kind": str(record.get("format_kind") or "metaqs"),
        }
        for opt_k in ("cwd", "inside_emacs", "ssh", "source_file"):
            if record.get(opt_k):
                attrs[opt_k] = str(record[opt_k])
        if exit_code is not None:
            attrs["exit_code"] = str(int(exit_code))
        spid = (
            record.get("session_pid")
            if record.get("session_pid") is not None
            else record.get("pid")
        )
        if spid is not None:
            attrs["session_pid"] = str(int(spid))
            attrs["pid"] = str(int(spid))
        if record.get("redacted_categories"):
            attrs["redacted_categories"] = ",".join(
                str(c) for c in record["redacted_categories"]
            )
        return sorted(set(tags)), metrics, attrs

    @classmethod
    def recordToEvent(
        cls,
        record: Mapping[str, Any],
        account: str = "",
        privacy_tier: str = "private",
    ) -> Dict[str, Any]:
        """Project one redacted Tier-1 v1/v2 Bash record into a QsEvent."""
        start_ms = int(record.get("timestamp_epoch_ms") or 0)
        raw_dur = record.get("dur_ms")
        dur_ms = max(0, int(raw_dur)) if raw_dur is not None else None
        end_ms = start_ms + dur_ms if (dur_ms is not None and dur_ms > 0) else start_ms
        host = str(record.get("host") or "local").strip() or "local"
        shell = (
            str(record.get("shell") or record.get("terminal") or "default").strip()
            or "default"
        )
        cmd = str(record.get("command") or "").strip()
        verb = str(record.get("primary_verb") or "").strip()
        subcmd = str(record.get("subcommand") or "").strip()
        entity_ref = f"{host}:{shell}"
        first_line = cmd.splitlines()[0] if cmd else ""
        title_src = f"{verb} {subcmd}".strip() if verb else first_line
        tags, metrics, attrs = cls._buildCommandMeta(record, host, shell, cmd, dur_ms)
        return proto.EventSchema.normalizeEvent(
            {
                "event_id": str(record.get("event_id") or ""),
                "stream": cls.STREAM_NAME,
                "event_kind": cls.KIND_COMMAND,
                "account": str(account or ""),
                "actor": str(record.get("user") or account or "local"),
                "start_epoch_ms": start_ms,
                "end_epoch_ms": end_ms,
                "entity_ref": entity_ref,
                "significance": int(record.get("significance") or 40),
                "privacy_tier": privacy_tier,
                "date_ymd": str(record.get("date_ymd") or ""),
                "title": f"[{entity_ref}] {title_src}"[:80],
                "text_body": cmd,
                "tags": tags,
                "metrics": metrics,
                "attrs": attrs,
                "payload_json": "",
            },
            default_stream=cls.STREAM_NAME,
            default_account=account,
        )

    @classmethod
    def _makeSessionEvent(
        cls,
        host: str,
        shell: str,
        burst: Sequence[Mapping[str, Any]],
        gap_minutes: float,
        account: str,
        privacy_tier: str,
    ) -> Dict[str, Any]:
        """Build one interval bash_session QsEvent for a (host, shell) burst."""
        first = burst[0]
        first_attrs = first.get("attrs") or {}
        start_ms = int(first.get("start_epoch_ms") or 0)
        end_ms = max(
            start_ms,
            *(
                int(e.get("end_epoch_ms") or e.get("start_epoch_ms") or 0)
                for e in burst
            ),
        )
        date_ymd = str(first.get("date_ymd") or "")
        entity_ref = f"{host}:{shell}"
        verb_counts: Dict[str, int] = {}
        cats: Set[str] = set()
        failed_n = red_n = 0
        for ev in burst:
            attrs = ev.get("attrs") or {}
            metrics = ev.get("metrics") or {}
            v = str(attrs.get("primary_verb") or "")
            if v:
                verb_counts[v] = verb_counts.get(v, 0) + 1
            if attrs.get("category"):
                cats.add(str(attrs["category"]))
            rc_raw = attrs.get("exit_code")
            if rc_raw is not None and str(rc_raw).strip() not in ("", "0"):
                failed_n += 1
            red_n += int(float(metrics.get("redacted_count") or 0))
        top_verbs = [
            v for v, _ in sorted(verb_counts.items(), key=lambda p: (-p[1], p[0]))[:5]
        ]
        dur_sec = round(max(0, end_ms - start_ms) / 1000.0, 3)
        sid_seed = f"{host}:{shell}:{date_ymd}:{start_ms}:{first.get('event_id')}"
        sid_hex = hashlib.sha256(sid_seed.encode("utf-8")).hexdigest()[:20]
        sess_attrs: Dict[str, str] = {
            "host": host,
            "shell": shell,
            "terminal": shell,
            "local_ts": str(first_attrs.get("local_ts") or ""),
            "tz_assumed": str(first_attrs.get("tz_assumed") or ""),
            "initial_pwd": str(first_attrs.get("initial_pwd") or ""),
            "top_verbs": ",".join(top_verbs),
            "categories": ",".join(sorted(cats)),
            "gap_minutes": str(gap_minutes),
        }
        if first_attrs.get("session_pid"):
            sess_attrs["session_pid"] = str(first_attrs["session_pid"])
        body = (
            f"Shell {entity_ref}: {len(burst)} cmds in {dur_sec:.1f}s "
            f"(top: {', '.join(top_verbs) or 'none'})"
        )
        return proto.EventSchema.normalizeEvent(
            {
                "event_id": f"bsess_{sid_hex}",
                "stream": cls.STREAM_NAME,
                "event_kind": cls.KIND_SESSION,
                "account": account,
                "actor": str(first.get("actor") or account or "local"),
                "start_epoch_ms": start_ms,
                "end_epoch_ms": end_ms,
                "entity_ref": entity_ref,
                "significance": min(85, 45 + min(30, len(burst) * 2)),
                "privacy_tier": privacy_tier,
                "date_ymd": date_ymd,
                "title": f"Session {entity_ref} ({len(burst)} cmds)"[:80],
                "text_body": body,
                "tags": sorted({"session", *cats}),
                "metrics": {
                    "command_count": float(len(burst)),
                    "duration_sec": dur_sec,
                    "failed_count": float(failed_n),
                    "redacted_count": float(red_n),
                    "unique_verbs": float(len(verb_counts)),
                },
                "attrs": sess_attrs,
                "payload_json": "",
            },
            default_stream=cls.STREAM_NAME,
            default_account=account,
        )

    @classmethod
    def buildSessions(
        cls,
        events: Sequence[Mapping[str, Any]],
        gap_minutes: float = DEFAULT_GAP_MINUTES,
        account: str = "",
        privacy_tier: str = "private",
    ) -> List[Dict[str, Any]]:
        """Group bash_command events strictly per (host, shell) into sessions."""
        gap_ms = int(max(1.0, float(gap_minutes) * 60.0 * 1000.0))
        by_shell: Dict[Tuple[str, str], List[Mapping[str, Any]]] = {}
        for ev in events:
            if str(ev.get("event_kind") or "") != cls.KIND_COMMAND:
                continue
            attrs = ev.get("attrs") or {}
            host = str(attrs.get("host") or "local")
            shell = str(attrs.get("shell") or attrs.get("terminal") or "default")
            by_shell.setdefault((host, shell), []).append(ev)

        sessions: List[Dict[str, Any]] = []
        for (host, shell), items in sorted(by_shell.items()):
            ordered = sorted(
                items,
                key=lambda e: (
                    int(e.get("start_epoch_ms") or 0),
                    str(e.get("event_id") or ""),
                ),
            )
            burst: List[Mapping[str, Any]] = []
            prev_ts = 0
            for ev in ordered:
                ts = int(ev.get("start_epoch_ms") or 0)
                if burst and (ts - prev_ts) > gap_ms:
                    sessions.append(
                        cls._makeSessionEvent(
                            host, shell, burst, gap_minutes, account, privacy_tier
                        )
                    )
                    burst = []
                burst.append(ev)
                prev_ts = ts
            if burst:
                sessions.append(
                    cls._makeSessionEvent(
                        host, shell, burst, gap_minutes, account, privacy_tier
                    )
                )
        sessions.sort(
            key=lambda e: (
                int(e.get("start_epoch_ms") or 0),
                str(e.get("event_id") or ""),
            )
        )
        return sessions

    def upsertRecords(
        self,
        records: Iterable[Mapping[str, Any]],
        gap_minutes: Optional[float] = None,
        day_format: Optional[str] = None,
        reset: bool = False,
    ) -> Dict[str, Any]:
        """Deduplicate bash_command events, rebuild day sessions, and update index."""
        eff_gap = self.gap_minutes if gap_minutes is None else max(0.1, float(gap_minutes))
        formats = self._targetFormats(day_format)
        if reset:
            self.resetLedgers()

        by_day: Dict[str, List[Dict[str, Any]]] = {}
        skipped_undated = 0
        for rec in records:
            ev = self.recordToEvent(
                rec, account=self.scope, privacy_tier=self.default_privacy_tier
            )
            ymd = str(ev.get("date_ymd") or "")
            if not proto.DayLedgerAdapter.isValidYmd(ymd):
                skipped_undated += 1
                continue
            by_day.setdefault(ymd, []).append(ev)

        commands_added = commands_dedup = sessions_written = 0
        written_paths: List[Path] = []
        for ymd in sorted(by_day.keys()):
            existing_cmds: Dict[str, Dict[str, Any]] = {}
            if not reset:
                for old_ev in self.day_ledger.loadDay(ymd, as_day_record=False):
                    if str(old_ev.get("event_kind") or "") == self.KIND_COMMAND:
                        eid = str(old_ev.get("event_id") or "")
                        if eid:
                            existing_cmds[eid] = dict(old_ev)
            for ev in by_day[ymd]:
                eid = str(ev["event_id"])
                if eid in existing_cmds:
                    commands_dedup += 1
                else:
                    existing_cmds[eid] = ev
                    commands_added += 1
            sorted_cmds = sorted(
                existing_cmds.values(),
                key=lambda e: (int(e.get("start_epoch_ms") or 0), str(e.get("event_id") or "")),
            )
            sessions = self.buildSessions(
                sorted_cmds,
                gap_minutes=eff_gap,
                account=self.scope,
                privacy_tier=self.default_privacy_tier,
            )
            sessions_written += len(sessions)
            combined = sorted(
                [*sorted_cmds, *sessions],
                key=lambda e: (
                    int(e.get("start_epoch_ms") or 0),
                    0 if e.get("event_kind") == self.KIND_COMMAND else 1,
                    str(e.get("event_id") or ""),
                ),
            )
            written_paths.extend(self._writeDayLedgers(ymd, combined, formats))

        index = self.rebuildIndex()
        return {
            "scope": self.scope,
            "account": self.account,
            "days_updated": len(by_day),
            "commands_added": commands_added,
            "commands_deduplicated": commands_dedup,
            "sessions_written": sessions_written,
            "skipped_undated": skipped_undated,
            "formats": list(formats),
            "written_paths": [str(p) for p in written_paths],
            "index": index,
        }

    @staticmethod
    def _matchesScope(
        attrs: Mapping[str, Any], host_filt: str, shell_filt: str
    ) -> bool:
        """Return True when event attrs match optional lowercase host/shell filters."""
        ev_host = str(attrs.get("host") or "local").strip().lower()
        ev_shell = (
            str(attrs.get("shell") or attrs.get("terminal") or "default").strip().lower()
        )
        if host_filt and ev_host != host_filt:
            return False
        if shell_filt and shell_filt not in (ev_shell, f"{ev_host}:{ev_shell}"):
            return False
        return True

    @staticmethod
    def _tallyCommand(ev: Mapping[str, Any], acc: Dict[str, Any]) -> None:
        """Accumulate verb, category, host, shell, error, and redaction counts."""
        attrs = ev.get("attrs") or {}
        metrics = ev.get("metrics") or {}
        acc["cmd_total"] += 1
        v = str(attrs.get("primary_verb") or "")
        if v:
            acc["verbs"][v] = acc["verbs"].get(v, 0) + 1
        c = str(attrs.get("category") or "other")
        acc["cats"][c] = acc["cats"].get(c, 0) + 1
        h = str(attrs.get("host") or "local")
        s = str(attrs.get("shell") or attrs.get("terminal") or "default")
        acc["hosts"][h] = acc["hosts"].get(h, 0) + 1
        sk = f"{h}:{s}"
        acc["shells"][sk] = acc["shells"].get(sk, 0) + 1
        rc_raw = attrs.get("exit_code")
        if rc_raw is not None and str(rc_raw).strip() not in ("", "0"):
            acc["failed_total"] += 1
        rcnt = int(float(metrics.get("redacted_count") or 0))
        if rcnt > 0:
            acc["red_cmds"] += 1
            acc["red_secs"] += rcnt

    def _scanStats(
        self, host_filter: str = "", shell_filter: str = ""
    ) -> Dict[str, Any]:
        """Scan Tier-2 daily ledgers and aggregate metrics (optionally scoped)."""
        h_filt = str(host_filter or "").strip().lower()
        s_filt = str(shell_filter or "").strip().lower()
        scoped = bool(h_filt or s_filt)
        matched_dates: List[str] = []
        acc: Dict[str, Any] = {
            "cmd_total": 0, "sess_total": 0, "failed_total": 0,
            "red_cmds": 0, "red_secs": 0,
            "verbs": {}, "cats": {}, "shells": {}, "hosts": {},
        }
        for ymd in self.day_ledger.listDates():
            day_hit = False
            for ev in self.day_ledger.loadDay(ymd, as_day_record=False):
                kind = str(ev.get("event_kind") or "")
                attrs = ev.get("attrs") or {}
                if not self._matchesScope(attrs, h_filt, s_filt):
                    continue
                if kind == self.KIND_SESSION:
                    acc["sess_total"] += 1
                    day_hit = True
                elif kind == self.KIND_COMMAND:
                    day_hit = True
                    self._tallyCommand(ev, acc)
            if not scoped or day_hit:
                matched_dates.append(ymd)

        ranked_shells = sorted(acc["shells"].items(), key=lambda p: (-p[1], p[0]))[:15]
        out: Dict[str, Any] = {
            "schema_version": 1,
            "stream": self.STREAM_NAME,
            "scope": self.scope,
            "account": self.account,
            "updated_at": self._clock_fn(),
            "day_count": len(matched_dates),
            "first_day_ymd": matched_dates[0] if matched_dates else "",
            "last_day_ymd": matched_dates[-1] if matched_dates else "",
            "command_count": acc["cmd_total"],
            "session_count": acc["sess_total"],
            "failed_count": acc["failed_total"],
            "redacted_commands": acc["red_cmds"],
            "redacted_secrets": acc["red_secs"],
            "day_formats": self._countDayFormats(matched_dates),
            "top_verbs": [
                {"verb": k, "count": v}
                for k, v in sorted(acc["verbs"].items(), key=lambda p: (-p[1], p[0]))[:15]
            ],
            "top_shells": [{"shell": k, "count": v} for k, v in ranked_shells],
            "top_terminals": [{"terminal": k, "count": v} for k, v in ranked_shells],
            "hosts": dict(sorted(acc["hosts"].items())),
            "categories": dict(sorted(acc["cats"].items(), key=lambda p: (-p[1], p[0]))),
        }
        if h_filt:
            out["host_filter"] = h_filt
        if s_filt:
            out["shell_filter"] = s_filt
        return out

    def rebuildIndex(self) -> Dict[str, Any]:
        """Scan all Tier-2 daily ledgers and atomically write index.json."""
        return self.writeIndex(self._scanStats())

    @staticmethod
    def _hitView(ev: Mapping[str, Any], ymd: str) -> Dict[str, Any]:
        """Project one matched bash_command QsEvent into a flat search hit."""
        attrs = ev.get("attrs") or {}
        metrics = ev.get("metrics") or {}
        ev_shell = str(attrs.get("shell") or attrs.get("terminal") or "default")
        spid_raw = attrs.get("session_pid") or attrs.get("pid")
        rc_raw = attrs.get("exit_code")
        dur_raw = metrics.get("duration_ms")
        return {
            "event_id": str(ev.get("event_id") or ""),
            "date_ymd": ymd,
            "local_ts": str(attrs.get("local_ts") or ""),
            "tz_assumed": str(attrs.get("tz_assumed") or ""),
            "start_epoch_ms": int(ev.get("start_epoch_ms") or 0),
            "end_epoch_ms": int(ev.get("end_epoch_ms") or 0),
            "duration_ms": int(round(float(dur_raw))) if dur_raw is not None else None,
            "host": str(attrs.get("host") or "local"),
            "shell": ev_shell,
            "terminal": ev_shell,
            "cwd": str(attrs.get("cwd") or ""),
            "initial_pwd": str(attrs.get("initial_pwd") or ""),
            "inside_emacs": str(attrs.get("inside_emacs") or ""),
            "ssh": str(attrs.get("ssh") or ""),
            "session_pid": int(spid_raw) if spid_raw not in (None, "") else None,
            "exit_code": int(rc_raw) if rc_raw not in (None, "") else None,
            "primary_verb": str(attrs.get("primary_verb") or ""),
            "category": str(attrs.get("category") or "other"),
            "command": str(ev.get("text_body") or ""),
        }

    def search(
        self,
        pattern: Optional[str] = None,
        terminal: Optional[str] = None,
        host: Optional[str] = None,
        verb: Optional[str] = None,
        category: Optional[str] = None,
        failed_only: bool = False,
        since_ymd: Optional[str] = None,
        until_ymd: Optional[str] = None,
        ignore_case: bool = True,
        limit: int = 50,
        shell: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Search bash_command events newest-first with regex and metadata filters."""
        rx = (
            re.compile(pattern, re.IGNORECASE if ignore_case else 0)
            if pattern
            else None
        )
        s_filt = str(shell or terminal or "").strip().lower()
        h_filt = str(host or "").strip().lower()
        v_filt = str(verb or "").strip().lower()
        c_filt = str(category or "").strip().lower()
        max_hits = max(1, int(limit))

        scoped = self._scopedDates(
            since_ymd=since_ymd, until_ymd=until_ymd, reverse=True
        )
        matches: List[Dict[str, Any]] = []
        total_matched = 0
        for ymd in scoped:
            for ev in reversed(self.day_ledger.loadDay(ymd, as_day_record=False)):
                if str(ev.get("event_kind") or "") != self.KIND_COMMAND:
                    continue
                attrs = ev.get("attrs") or {}
                if not self._matchesScope(attrs, h_filt, s_filt):
                    continue
                if v_filt and str(attrs.get("primary_verb") or "").lower() != v_filt:
                    continue
                if c_filt and str(attrs.get("category") or "").lower() != c_filt:
                    continue
                rc_raw = attrs.get("exit_code")
                if failed_only and (rc_raw is None or str(rc_raw).strip() in ("", "0")):
                    continue
                cmd_text = str(ev.get("text_body") or "")
                cwd_text = str(attrs.get("cwd") or "")
                init_pwd = str(attrs.get("initial_pwd") or "")
                if rx is not None and not (
                    rx.search(cmd_text) or rx.search(cwd_text) or rx.search(init_pwd)
                ):
                    continue
                total_matched += 1
                if len(matches) < max_hits:
                    matches.append(self._hitView(ev, ymd))

        return {
            "scope": self.scope,
            "account": self.account,
            "pattern": pattern or "",
            "scanned_days": len(scoped),
            "total_matched": total_matched,
            "returned": len(matches),
            "matches": matches,
        }

    def stats(
        self,
        host: Optional[str] = None,
        shell: Optional[str] = None,
        terminal: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Return persisted index.json summary or host/shell-filtered stats."""
        eff_shell = str(shell or terminal or "").strip()
        if (host and str(host).strip()) or eff_shell:
            return self._scanStats(
                host_filter=str(host or ""), shell_filter=eff_shell
            )
        loaded = self.loadIndex()
        return loaded if loaded is not None else self.rebuildIndex()
