#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.ProgressReporter."""

import contextlib
import io
from pathlib import Path
import sys
import tempfile
import unittest

PROJECT_ROOT = Path(__file__).resolve().parents[5]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy.core import log  # noqa: E402  # ProgressColumn, ProgressTable
from mxy.qs import takeout  # noqa: E402  # ProgressReporter


class _FlushTrackingBuffer(io.StringIO):
    """In-memory TextIO buffer counting explicit flush calls."""

    def __init__(self) -> None:
        super().__init__()
        self.flush_calls = 0

    def flush(self) -> None:
        self.flush_calls += 1
        super().flush()


class TestProgressReporter(unittest.TestCase):
    """Verify silent default, entry/clock cadence, scoped context, and shim."""

    def test_isEnabled(self) -> None:
        """Default to silent no-op when sink_fn and event_fn are omitted."""
        rep = takeout.ProgressReporter()
        self.assertFalse(rep.isEnabled())
        for _ in range(10):
            self.assertIsNone(rep.recordEntry(is_novel=True))
        self.assertIsNone(rep.finish())
        self.assertEqual(rep.scanned_entries, 10)
        self.assertEqual(rep.novel_cells, 10)
        self.assertEqual(rep.emitted_count, 0)

        rep.reset(stage="rescan")
        self.assertEqual(rep.stage, "rescan")
        self.assertEqual(rep.scanned_entries, 0)

        disabled = takeout.ProgressReporter.forStderr(enabled=False)
        self.assertFalse(disabled.isEnabled())

        with self.assertRaises(ValueError):
            takeout.ProgressReporter(every_entries=0)
        with self.assertRaises(ValueError):
            takeout.ProgressReporter(min_interval_sec=-0.5)

    def test_recordEntry(self) -> None:
        """Emit periodic lines on every_entries or >= min_interval_sec."""
        now = [100.0]
        lines: list[str] = []
        events: list[dict] = []
        rep = takeout.ProgressReporter(
            sink_fn=lines.append,
            event_fn=events.append,
            clock_fn=lambda: now[0],
            every_entries=5,
            min_interval_sec=2.0,
            stage="MyActivity.json",
        )

        for idx in range(5):
            now[0] += 0.2
            rep.recordEntry(is_novel=(idx % 2 == 0))
        self.assertEqual(len(lines), 1)
        self.assertTrue("scanned=5" in lines[0], lines[0])
        self.assertTrue("new=3 dedup=2" in lines[0], lines[0])
        self.assertEqual(events[0]["scanned_entries"], 5)
        self.assertGreater(events[0]["elapsed_sec"], 0.5)

        now[0] += 2.5
        snap_time = rep.recordEntry(is_novel=False)
        self.assertIsNotNone(snap_time)
        self.assertEqual(len(lines), 2)
        self.assertTrue("scanned=6" in lines[1], lines[1])
        self.assertTrue("new=3 dedup=3" in lines[1], lines[1])

        now[0] += 0.3
        rep.recordEntry(is_novel=True)
        done_snap = rep.finish()
        self.assertIsNotNone(done_snap)
        assert done_snap is not None
        self.assertTrue(done_snap["final"])
        self.assertTrue("(done)" in lines[-1], lines[-1])
        self.assertIsNone(rep.finish())

    def test_forStderr(self) -> None:
        """Flush lines to custom stream and restore ContextVar scopes."""
        with tempfile.TemporaryDirectory() as tmp:
            log_file = Path(tmp).resolve() / "progress.log"
            buf = io.StringIO()
            t_val = [10.0]
            rep = takeout.ProgressReporter.forStderr(
                stage="compact",
                every_entries=2,
                min_interval_sec=2.0,
                enabled=True,
                stream=buf,
                clock_fn=lambda: t_val[0],
            )
            self.assertIsNone(takeout.ProgressReporter.coerce(None))
            with takeout.ProgressReporter.scoped(rep):
                self.assertIs(takeout.ProgressReporter.coerce(None), rep)
                t_val[0] = 10.5
                rep.emitMessage("unpack", "Extracted 1 \x60archive\x60")
                rep.recordEntry(is_novel=True)
                t_val[0] = 11.0
                rep.recordEntry(is_novel=False)
                with takeout.ProgressReporter.scoped(None):
                    self.assertIsNone(takeout.ProgressReporter.coerce(None))
                self.assertIs(takeout.ProgressReporter.coerce(None), rep)
            self.assertIsNone(takeout.ProgressReporter.coerce(None))

            log_file.write_text(buf.getvalue(), encoding="utf-8")
            saved = log_file.read_text(encoding="utf-8")
            self.assertTrue(
                "Extracted 1 archive" in saved,
                f"Missing message in {len(saved)}B (head={saved[:120]!r})",
            )
            self.assertTrue(
                "new=1 dedup=1" in saved,
                f"Missing cell stats in {len(saved)}B (head={saved[:120]!r})",
            )
            self.assertTrue("\x60" not in saved, "Unexpected backtick in log")

    def test_forStdout(self) -> None:
        """Resolve sys.stdout dynamically, flush writes, and honor quiet mode."""
        t_val = [50.0]
        rep = takeout.ProgressReporter.for_stdout(
            stage="pareto", clock_fn=lambda: t_val[0]
        )
        tracked = _FlushTrackingBuffer()
        with contextlib.redirect_stdout(tracked):
            t_val[0] = 50.4
            self.assertTrue(rep.emitStep("pareto", "Scanning sprint ledgers"))
        self.assertGreaterEqual(tracked.flush_calls, 1)
        out = tracked.getvalue()
        self.assertTrue("[PROGRESS pareto] Scanning sprint ledgers" in out, out)

        quiet_rep = takeout.ProgressReporter.forStdout(enabled=False)
        self.assertFalse(quiet_rep.isEnabled())
        self.assertFalse(quiet_rep.emitStep("pareto", "Suppressed"))
        self.assertIsNone(takeout.ProgressReporter.coerce(False))
        auto_rep = takeout.ProgressReporter.coerce(True)
        self.assertIsNotNone(auto_rep)
        assert auto_rep is not None
        self.assertTrue(auto_rep.isEnabled())

    def test_emitStep(self) -> None:
        """Gate [k/N] milestones by every/clock cadence and clamp <=80 cols."""
        now = [20.0]
        lines: list[str] = []
        rep = takeout.ProgressReporter(
            sink_fn=lines.append,
            clock_fn=lambda: now[0],
            min_interval_sec=2.0,
            stage="audit",
        )
        for idx in range(1, 7):
            now[0] += 0.2
            rep.emit_step(
                "audit",
                "Hydrating \x60chat\x60 mirror \u2014 long path segment " * 3,
                current=idx,
                total=6,
                every=3,
            )
        self.assertEqual(len(lines), 3)
        self.assertTrue("[1/6]" in lines[0], lines[0])
        self.assertTrue("[3/6]" in lines[1], lines[1])
        self.assertTrue("[6/6]" in lines[2], lines[2])
        for ln in lines:
            self.assertLessEqual(len(ln), 80, ln)
            self.assertTrue("\x60" not in ln and "\u2014" not in ln, ln)

    def test_subphase(self) -> None:
        """Stay 100% silent when a sub-phase finishes in < 1.5s."""
        now = [10.0]
        lines: list[str] = []
        rep = takeout.ProgressReporter(
            sink_fn=lines.append,
            clock_fn=lambda: now[0],
            min_interval_sec=2.0,
            stage="pack",
        )
        with rep.subphase("Matching warm headers", silence_sec=1.5):
            for idx in range(1, 11):
                now[0] += 0.14
                self.assertFalse(
                    rep.emitSubstep(
                        "Matching warm headers",
                        current=idx,
                        total=10,
                        every=2,
                    )
                )
        self.assertEqual(lines, [])
        with self.assertRaises(ValueError):
            with rep.subphase("invalid", silence_sec=-0.1):
                pass

    def test_emitSubstep(self) -> None:
        """Emit indented <=80-col heartbeats at >=1.5s and >=2.0s/item cadence."""
        now = [100.0]
        tracked = _FlushTrackingBuffer()
        rep = takeout.ProgressReporter.forStdout(
            stage="pack",
            min_interval_sec=2.0,
            stream=tracked,
            clock_fn=lambda: now[0],
        )
        rep.emitStep("pack", "Scanning sprint ledgers and selecting targets")
        with rep.subphase("Cold header scan"):
            now[0] = 101.2
            self.assertFalse(
                rep.emit_substep("Scanning \x60headers\x60", current=1, total=8, every=4)
            )
            now[0] = 101.6
            self.assertTrue(
                rep.emit_substep(
                    "Scanning \x60headers\x60 \u2014 cold JSON " * 3,
                    current=2,
                    total=8,
                    every=4,
                )
            )
            now[0] = 102.1
            self.assertFalse(
                rep.emitSubstep("Scanning headers", current=3, total=8, every=4)
            )
            now[0] = 102.4
            self.assertTrue(
                rep.emitSubstep("Scanning headers", current=6, total=8, every=4)
            )
            now[0] = 104.6
            self.assertTrue(
                rep.emitSubstep("Scanning headers", current=7, total=8, every=4)
            )
            now[0] = 104.8
            self.assertTrue(
                rep.emitSubstep("Scanning headers", current=8, total=8, every=4)
            )
        out_lines = tracked.getvalue().splitlines()
        self.assertEqual(len(out_lines), 5)
        self.assertGreaterEqual(tracked.flush_calls, 5)
        for sub_ln in out_lines[1 : ]:
            self.assertTrue(sub_ln.startswith("  - ["), sub_ln)
            self.assertLessEqual(len(sub_ln), 80, sub_ln)
            self.assertTrue("\x60" not in sub_ln and "\u2014" not in sub_ln, sub_ln)
        self.assertTrue("  - [2/8] " in out_lines[1], out_lines[1])
        self.assertTrue("  - [6/8] " in out_lines[2], out_lines[2])
        self.assertTrue("  - [7/8] " in out_lines[3], out_lines[3])
        self.assertTrue("  - [8/8] " in out_lines[4], out_lines[4])

        quiet = takeout.ProgressReporter.forStdout(enabled=False, clock_fn=lambda: 99.0)
        self.assertFalse(quiet.emitSubstep("Suppressed", current=1, total=1, silence_sec=0.0))

    def test_formatLine(self) -> None:
        """Verify formatLine formatting and callback coercion."""
        captured: list[dict] = []
        coerced = takeout.ProgressReporter.coerce(captured.append)
        self.assertIsNotNone(coerced)
        assert coerced is not None
        coerced.every_entries = 1
        snap = coerced.recordEntry()
        self.assertIsNotNone(snap)
        self.assertEqual(len(captured), 1)
        line = takeout.ProgressReporter.formatLine(captured[0])
        self.assertTrue("[PROGRESS scan]" in line, line)

    def test_startTable_stdout(self) -> None:
        """Bind a section-local ProgressTable and flush headers eagerly before step()."""
        now = [100.0]
        tracked = _FlushTrackingBuffer()
        rep = takeout.ProgressReporter.forStdout(
            stage="audit", stream=tracked, clock_fn=lambda: now[0]
        )
        now[0] = 536.0
        cols = [
            log.ProgressColumn.uidColumn(),
            log.ProgressColumn.counterColumn("turns", width=5),
        ]
        tbl = rep.startTable("Loading Tier-2 chats", total=4, columns=cols, every=2)
        self.assertIsInstance(tbl, log.ProgressTable)
        self.assertEqual(tracked.flush_calls, 1)
        self.assertTrue("Loading Tier-2 chats (4 total)" in tracked.getvalue())
        self.assertTrue(tbl.step(uid="chat0001", turns=10))
        now[0] = 539.2
        self.assertTrue(tbl.step(uid="chat0002", turns=20))
        self.assertEqual(tbl.elapsedSec(), 3)
        self.assertGreaterEqual(tracked.flush_calls, 3)
        out = tracked.getvalue()
        self.assertTrue("chat0002" in out, out)
        self.assertIs(rep.start_table.__func__, takeout.ProgressReporter.startTable)

    def test_startTable_stderr(self) -> None:
        """Route forStderr and json_mode tables dynamically to sys.stderr."""
        now = [10.0]
        out_buf = io.StringIO()
        err_buf = _FlushTrackingBuffer()
        rep_err = takeout.ProgressReporter.forStderr(clock_fn=lambda: now[0])
        rep_json = takeout.ProgressReporter.forStdout(clock_fn=lambda: now[0])
        with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
            t1 = rep_err.startTable("Stderr loop", total=2, every=1)
            t1.step(uid="a1")
            t2 = rep_json.startTable("Json loop", total=2, every=1, json_mode=True)
            t2.step(uid="b2")
        self.assertEqual(out_buf.getvalue(), "")
        err_txt = err_buf.getvalue()
        self.assertTrue("Stderr loop (2 total)" in err_txt, err_txt)
        self.assertTrue("Json loop (2 total)" in err_txt, err_txt)
        self.assertGreaterEqual(err_buf.flush_calls, 2)

    def test_startTable_sink(self) -> None:
        """Forward ProgressTable rows through custom sink_fn callbacks."""
        now = [25.0]
        lines: list[str] = []
        rep = takeout.ProgressReporter(sink_fn=lines.append, clock_fn=lambda: now[0])
        tbl = rep.startTable("Sink loop", total=2, every=1)
        self.assertTrue(tbl.step(uid="u1"))
        self.assertTrue(any("Sink loop (2 total)" in ln for ln in lines), lines)
        self.assertTrue(any("u1" in ln for ln in lines), lines)

    def test_startTable_quiet(self) -> None:
        """Suppress ProgressTable output when reporter is disabled or silent."""
        buf = io.StringIO()
        disabled = takeout.ProgressReporter.forStdout(enabled=False, stream=buf)
        silent = takeout.ProgressReporter()
        t_dis = disabled.startTable("Hidden", total=3, every=1)
        t_sil = silent.startTable("Silent", total=3, every=1)
        self.assertFalse(t_dis.step(uid="u1"))
        self.assertFalse(t_sil.step(uid="u1"))
        self.assertEqual(buf.getvalue(), "")

    def test_startTable_deferred(self) -> None:
        """Forward eager_header=False so headers wait until start() or step()."""
        now = [15.0]
        tracked = _FlushTrackingBuffer()
        rep = takeout.ProgressReporter.forStdout(
            stage="audit", stream=tracked, clock_fn=lambda: now[0]
        )
        tbl = rep.startTable("Deferred loop", total=2, every=1, eager_header=False)
        self.assertEqual(tracked.getvalue(), "")
        self.assertEqual(tracked.flush_calls, 0)
        self.assertTrue(tbl.start())
        self.assertEqual(tracked.flush_calls, 1)
        self.assertTrue("Deferred loop (2 total)" in tracked.getvalue())


if __name__ == "__main__":
    unittest.main()
