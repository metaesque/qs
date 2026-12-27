"""Bounded periodic progress telemetry for streaming Google Takeout imports."""

from contextlib import contextmanager
import contextvars
import sys
import time
import types
from typing import (
    Any,
    Callable,
    Dict,
    Iterator,
    Mapping,
    Optional,
    Sequence,
    TextIO,
    Union,
)

from mxy.core import log  # ProgressColumn, ProgressTable

ProgressSink = Callable[[str], None]
ProgressEventCallback = Callable[[Dict[str, Any]], None]
ProgressArg = Union["ProgressReporter", ProgressEventCallback, bool, None]

_ACTIVE_REPORTER: contextvars.ContextVar[Optional["ProgressReporter"]] = (
    contextvars.ContextVar("wmc_qs_takeout_active_progress", default=None)
)


class ProgressReporter:
    """Emits bounded entry-count or wall-clock progress updates during scans."""

    DEFAULT_EVERY_ENTRIES: int = 500
    DEFAULT_MIN_INTERVAL_SEC: float = 2.0
    DEFAULT_SUBPHASE_SILENCE_SEC: float = 1.5
    MAX_PROGRESS_COLS: int = 80

    def __init__(
        self,
        sink_fn: Optional[ProgressSink] = None,
        event_fn: Optional[ProgressEventCallback] = None,
        clock_fn: Optional[Callable[[], float]] = None,
        every_entries: int = DEFAULT_EVERY_ENTRIES,
        min_interval_sec: float = DEFAULT_MIN_INTERVAL_SEC,
        stage: str = "scan",
    ) -> None:
        """Bind line/event sinks, monotonic clock, and reporting thresholds."""
        if int(every_entries) < 1:
            raise ValueError(
                f"every_entries must be >= 1; got {every_entries!r}."
            )
        if float(min_interval_sec) < 0.0:
            raise ValueError(
                f"min_interval_sec must be >= 0.0; got {min_interval_sec!r}."
            )
        self._sink_fn: Optional[ProgressSink] = sink_fn
        self._event_fn: Optional[ProgressEventCallback] = event_fn
        self._clock_fn: Callable[[], float] = (
            clock_fn if clock_fn is not None else time.monotonic
        )
        self.every_entries: int = int(every_entries)
        self.min_interval_sec: float = float(min_interval_sec)
        self.stage: str = str(stage or "scan").strip() or "scan"
        self.reset(stage=self.stage)

    @classmethod
    def forStderr(
        cls,
        stage: str = "takeout",
        every_entries: int = DEFAULT_EVERY_ENTRIES,
        min_interval_sec: float = DEFAULT_MIN_INTERVAL_SEC,
        enabled: bool = True,
        stream: Optional[TextIO] = None,
        clock_fn: Optional[Callable[[], float]] = None,
    ) -> "ProgressReporter":
        """Construct a flushed stderr or TextIO reporter when enabled."""
        if not enabled:
            return cls(
                sink_fn=None,
                clock_fn=clock_fn,
                every_entries=every_entries,
                min_interval_sec=min_interval_sec,
                stage=stage,
            )

        def _writeFlushed(line: str) -> None:
            target = stream if stream is not None else sys.stderr
            print(line, file=target, flush=True)

        rep = cls(
            sink_fn=_writeFlushed,
            clock_fn=clock_fn,
            every_entries=every_entries,
            min_interval_sec=min_interval_sec,
            stage=stage,
        )
        rep._stream = stream
        rep._prefer_stderr = True
        rep._has_stream_target = True
        return rep

    @classmethod
    def forStdout(
        cls,
        stage: str = "qs",
        every_entries: int = DEFAULT_EVERY_ENTRIES,
        min_interval_sec: float = DEFAULT_MIN_INTERVAL_SEC,
        enabled: bool = True,
        stream: Optional[TextIO] = None,
        clock_fn: Optional[Callable[[], float]] = None,
    ) -> "ProgressReporter":
        """Construct a flushed stdout or TextIO reporter when enabled."""
        if not enabled:
            return cls(
                sink_fn=None,
                clock_fn=clock_fn,
                every_entries=every_entries,
                min_interval_sec=min_interval_sec,
                stage=stage,
            )

        def _writeFlushed(line: str) -> None:
            target = stream if stream is not None else sys.stdout
            print(line, file=target, flush=True)

        rep = cls(
            sink_fn=_writeFlushed,
            clock_fn=clock_fn,
            every_entries=every_entries,
            min_interval_sec=min_interval_sec,
            stage=stage,
        )
        rep._stream = stream
        rep._prefer_stderr = False
        rep._has_stream_target = True
        return rep

    @classmethod
    def coerce(
        cls,
        progress: ProgressArg = None,
        use_scoped_default: bool = True,
    ) -> Optional["ProgressReporter"]:
        """Resolve an explicit reporter, bool flag, callback, or scoped default."""
        if isinstance(progress, ProgressReporter):
            return progress
        if progress is True:
            return cls.forStdout()
        if progress is False:
            return None
        if callable(progress):
            return cls(event_fn=progress)
        if use_scoped_default:
            return _ACTIVE_REPORTER.get()
        return None

    @classmethod
    @contextmanager
    def scoped(
        cls, reporter: Optional["ProgressReporter"]
    ) -> Iterator[Optional["ProgressReporter"]]:
        """Bind reporter or None in a ContextVar scope for nested readers."""
        token = _ACTIVE_REPORTER.set(reporter)
        try:
            yield reporter
        finally:
            _ACTIVE_REPORTER.reset(token)

    def isEnabled(self) -> bool:
        """Return True when a text sink or structured event callback is set."""
        return self._sink_fn is not None or self._event_fn is not None

    def reset(self, stage: Optional[str] = None) -> None:
        """Reset counters and anchor start/last-emit timestamps for a pass."""
        if stage is not None and str(stage).strip():
            self.stage = str(stage).strip()
        now = float(self._clock_fn())
        self._started_at: float = now
        self._last_emit_at: float = now
        self._last_emit_entries: int = 0
        self._sub_label: str = ""
        self._sub_started_at: float = now
        self._sub_last_emit_at: float = now
        self._sub_last_emit_cur: int = 0
        self._sub_emitted: int = 0
        self._sub_silence_sec: float = self.DEFAULT_SUBPHASE_SILENCE_SEC
        self.scanned_entries: int = 0
        self.novel_cells: int = 0
        self.deduplicated_cells: int = 0
        self.emitted_count: int = 0

    def snapshot(
        self, final: bool = False, stage: Optional[str] = None
    ) -> Dict[str, Any]:
        """Build a structured telemetry snapshot with rate and elapsed time."""
        now = float(self._clock_fn())
        elapsed = max(0.0, now - self._started_at)
        rate = (
            (self.scanned_entries / elapsed)
            if elapsed > 1e-9
            else float(self.scanned_entries)
        )
        eff_stage = (
            str(stage).strip()
            if (stage and str(stage).strip())
            else self.stage
        )
        return {
            "stage": eff_stage,
            "scanned_entries": self.scanned_entries,
            "novel_cells": self.novel_cells,
            "deduplicated_cells": self.deduplicated_cells,
            "elapsed_sec": round(elapsed, 3),
            "rate_per_sec": round(rate, 1),
            "final": bool(final),
        }

    @staticmethod
    def _cleanToken(raw_text: Any) -> str:
        """Sanitize progress text by stripping backticks, dollar signs, and em-dashes."""
        cleaned = (
            str(raw_text or "")
            .replace("\x60", "")
            .replace("\x24", "USD ")
            .replace("\u2014", "--")
            .replace("\u2013", "-")
        )
        return " ".join(cleaned.split())

    @staticmethod
    def formatLine(snap: Mapping[str, Any]) -> str:
        """Format one concise zero-backtick progress line from a snapshot."""
        stage_lbl = str(snap.get("stage") or "scan")
        scanned = int(snap.get("scanned_entries") or 0)
        novel = int(snap.get("novel_cells") or 0)
        dedup = int(snap.get("deduplicated_cells") or 0)
        rate = float(snap.get("rate_per_sec") or 0.0)
        elapsed = float(snap.get("elapsed_sec") or 0.0)
        done_sfx = " (done)" if snap.get("final") else ""
        cell_clause = (
            f" | new={novel :,} dedup={dedup :,}"
            if (novel > 0 or dedup > 0)
            else ""
        )
        return (
            f"  [PROGRESS {stage_lbl}] scanned={scanned :,}{cell_clause} | "
            f"rate={rate :.1f}/s | elapsed={elapsed :.1f}s{done_sfx}"
        )

    def emitMessage(self, stage: str, detail: str) -> None:
        """Emit an immediate milestone line when a text sink is active."""
        if self._sink_fn is None:
            return
        elapsed = max(0.0, float(self._clock_fn()) - self._started_at)
        clean_stage = self._cleanToken(stage or self.stage) or "scan"
        clean_detail = self._cleanToken(detail)
        self._sink_fn(
            f"  [PROGRESS {clean_stage}] {clean_detail} | elapsed={elapsed :.1f}s"
        )
        self.emitted_count += 1

    def emitStep(
        self,
        stage: str,
        detail: str,
        current: Optional[int] = None,
        total: Optional[int] = None,
        every: int = 1,
    ) -> bool:
        """Emit a <=80-column zero-backtick milestone at bounded [k/N] cadence."""
        if self._sink_fn is None:
            return False
        now = float(self._clock_fn())
        idx_prefix = ""
        if current is not None and total is not None:
            cur_i, tot_i = max(0, int(current)), max(0, int(total))
            step_every = max(1, int(every))
            if tot_i > 0 and 1 < cur_i < tot_i:
                on_step = (cur_i % step_every) == 0
                on_clock = (now - self._last_emit_at) >= self.min_interval_sec
                if not on_step and not on_clock:
                    return False
            idx_prefix = f"[{cur_i}/{tot_i}] "
        self._last_emit_at = now
        self._sub_started_at = now
        self._sub_last_emit_at = now
        self._sub_last_emit_cur = 0
        self._sub_emitted = 0
        elapsed = max(0.0, now - self._started_at)
        clean_stage = (self._cleanToken(stage or self.stage) or "qs")[ : 14]
        body = f"{idx_prefix}{self._cleanToken(detail)}".strip()
        prefix = f"[PROGRESS {clean_stage}] "
        suffix = f" ({elapsed :.1f}s)"
        budget = max(8, self.MAX_PROGRESS_COLS - len(prefix) - len(suffix))
        if len(body) > budget:
            body = body[ : max(1, budget - 3)].rstrip() + "..."
        self._sink_fn((prefix + body + suffix)[ : self.MAX_PROGRESS_COLS])
        self.emitted_count += 1
        return True

    @contextmanager
    def subphase(
        self,
        label: str = "",
        silence_sec: float = DEFAULT_SUBPHASE_SILENCE_SEC,
    ) -> Iterator["ProgressReporter"]:
        """Anchor a sub-phase timer that stays silent below silence_sec."""
        if float(silence_sec) < 0.0:
            raise ValueError(
                f"silence_sec must be >= 0.0; got {silence_sec!r}."
            )
        prev = (
            self._sub_label,
            self._sub_started_at,
            self._sub_last_emit_at,
            self._sub_last_emit_cur,
            self._sub_emitted,
            self._sub_silence_sec,
        )
        now = float(self._clock_fn())
        self._sub_label = self._cleanToken(label)
        self._sub_started_at = now
        self._sub_last_emit_at = now
        self._sub_last_emit_cur = 0
        self._sub_emitted = 0
        self._sub_silence_sec = float(silence_sec)
        try:
            yield self
        finally:
            (
                self._sub_label,
                self._sub_started_at,
                self._sub_last_emit_at,
                self._sub_last_emit_cur,
                self._sub_emitted,
                self._sub_silence_sec,
            ) = prev

    def emitSubstep(
        self,
        detail: str = "",
        current: Optional[int] = None,
        total: Optional[int] = None,
        every: Optional[int] = None,
        silence_sec: Optional[float] = None,
    ) -> bool:
        """Emit an indented <=80-col sub-phase heartbeat once >= silence_sec."""
        if self._sink_fn is None:
            return False
        now = float(self._clock_fn())
        sub_elapsed = max(0.0, now - self._sub_started_at)
        gate_sec = (
            self._sub_silence_sec
            if silence_sec is None
            else max(0.0, float(silence_sec))
        )
        if sub_elapsed < gate_sec:
            return False
        has_counts = current is not None and total is not None
        cur_i = max(0, int(current)) if has_counts else 0
        tot_i = max(0, int(total)) if has_counts else 0
        if self._sub_emitted > 0:
            on_clock = (now - self._sub_last_emit_at) >= self.min_interval_sec
            on_item = False
            if has_counts:
                step_every = (
                    max(1, int(every))
                    if every is not None
                    else self.every_entries
                )
                is_final = tot_i > 0 and cur_i == tot_i
                progressed = cur_i != self._sub_last_emit_cur
                on_item = (cur_i - self._sub_last_emit_cur) >= step_every or (
                    is_final and progressed
                )
            if not on_clock and not on_item:
                return False
        self._sub_last_emit_at = now
        self._last_emit_at = now
        if has_counts:
            self._sub_last_emit_cur = cur_i
        self._sub_emitted += 1
        self.emitted_count += 1
        idx_prefix = f"[{cur_i}/{tot_i}] " if has_counts else ""
        raw_lbl = detail or self._sub_label or self.stage
        body = f"{idx_prefix}{self._cleanToken(raw_lbl)}".strip()
        prefix = "  - "
        suffix = f" ({sub_elapsed :.1f}s)"
        budget = max(8, self.MAX_PROGRESS_COLS - len(prefix) - len(suffix))
        if len(body) > budget:
            body = body[ : max(1, budget - 3)].rstrip() + "..."
        self._sink_fn((prefix + body + suffix)[ : self.MAX_PROGRESS_COLS])
        return True

    def _emitSnapshot(
        self, final: bool, stage: Optional[str] = None
    ) -> Dict[str, Any]:
        """Dispatch formatted line and/or event dict and update watermarks."""
        now = float(self._clock_fn())
        snap = self.snapshot(final=final, stage=stage)
        self._last_emit_at = now
        self._last_emit_entries = self.scanned_entries
        self.emitted_count += 1
        if self._event_fn is not None:
            self._event_fn(dict(snap))
        if self._sink_fn is not None:
            self._sink_fn(self.formatLine(snap))
        return snap

    def recordEntry(
        self,
        count: int = 1,
        is_novel: Optional[bool] = None,
        stage: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Advance counters and emit progress when entry or time cadence hits."""
        step = max(0, int(count))
        if step == 0:
            return None
        self.scanned_entries += step
        if is_novel is True:
            self.novel_cells += step
        elif is_novel is False:
            self.deduplicated_cells += step

        if not self.isEnabled():
            return None
        now = float(self._clock_fn())
        entries_delta = self.scanned_entries - self._last_emit_entries
        time_delta = now - self._last_emit_at
        if (
            entries_delta >= self.every_entries
            or time_delta >= self.min_interval_sec
        ):
            return self._emitSnapshot(final=False, stage=stage)
        return None

    def finish(self, stage: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Emit final summary update if unemitted entries remain active."""
        if not self.isEnabled() or self.scanned_entries == 0:
            return None
        if (
            self._last_emit_entries == self.scanned_entries
            and self.emitted_count > 0
        ):
            return None
        return self._emitSnapshot(final=True, stage=stage)

    def startTable(
        self,
        title: str,
        total: int,
        columns: Optional[Sequence[Any]] = None,
        every: Optional[int] = None,
        heartbeat_sec: float = 5.0,
        repeat_header_every: int = 40,
        json_mode: bool = False,
        eager_header: bool = True,
    ) -> Any:
        """Create a section-local mxy.core.log.ProgressTable bound to this reporter."""
        is_quiet = self._sink_fn is None
        target_stream: Optional[Any] = None
        eff_json = bool(json_mode)
        if not is_quiet:
            if getattr(self, "_has_stream_target", False):
                target_stream = getattr(self, "_stream", None)
                if getattr(self, "_prefer_stderr", False):
                    eff_json = True
            else:
                sink = self._sink_fn
                assert sink is not None

                def _writeSink(text: str) -> int:
                    for ln in text.splitlines():
                        sink(ln)
                    return len(text)

                target_stream = types.SimpleNamespace(
                    write=_writeSink, flush=lambda: None
                )
        return log.ProgressTable(
            title=title,
            total=total,
            columns=columns,
            every=every,
            heartbeat_sec=heartbeat_sec,
            repeat_header_every=repeat_header_every,
            stream=target_stream,
            json_mode=eff_json,
            quiet=is_quiet,
            clock=self._clock_fn,
            eager_header=eager_header,
        )

    # Legacy snake_case compatibility aliases.
    for_stderr = forStderr
    for_stdout = forStdout
    is_enabled = isEnabled
    format_line = formatLine
    emit_message = emitMessage
    emit_step = emitStep
    emit_substep = emitSubstep
    record_entry = recordEntry
    _emit_snapshot = _emitSnapshot
    start_table = startTable
