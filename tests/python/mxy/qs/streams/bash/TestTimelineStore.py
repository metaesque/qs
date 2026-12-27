#!/usr/bin/env python3
"""Unit tests for mxy.qs.streams.bash.TimelineStore."""

import importlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

PROJECT_ROOT = Path(__file__).resolve().parents[6]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy import qs  # noqa: E402  # Paths
from mxy.qs import proto, streams  # noqa: E402  # EventFrameStore, EventSchema, BaseTimelineStore
from mxy.qs.streams import bash  # noqa: E402  # HistoryParser, TimelineStore


class TestTimelineStore(unittest.TestCase):
    """Verify per-(host, shell) Bash Tier-2 sessions, MetaQS attrs, and filters."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths root inside a resolved temp directory."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={})

    @staticmethod
    def _sampleRecs() -> list:
        """Build authentic metaqs.sh records across two hosts and three shells."""
        carolyn_log = (
            "# HOST: peridot USER: wmh PID: 4100 SHELL: Carolyn DATE: 20261219-100000 PWD: /Users/alice/projects/qs\n"
            "20261219-100000\x0cB\x0c0\x0cgit status -sb\n"
            "20261219-100500\x0cB\x0c1\x0cpytest -q\n"
            "20261219-113000\x0cB\x0c0\x0cmake -C qs test\n"
        )
        todd_log = (
            "# HOST: peridot USER: wmh PID: 4200 SHELL: Todd DATE: 20261219-100200 PWD: /Users/alice/projects/hcip\n"
            "20261219-100200\x0cB\x0c0\x0cgit log -n 3\n"
        )
        amethyst_log = (
            "# HOST: amethyst2 USER: wmh PID: 8100 SHELL: Carolyn DATE: 20261219-100300 PWD: /srv/ai\n"
            "20261219-100300\x0cB\x0c0\x0cOPENAI_API_KEY=sk-proj-AbCdEf0123456789AbCdEf0123456789 python3 run.py\n"
        )
        recs = list(bash.HistoryParser.iterText(carolyn_log, tz="America/Edmonton"))
        recs.extend(bash.HistoryParser.iterText(todd_log, tz="America/Edmonton"))
        recs.extend(bash.HistoryParser.iterText(amethyst_log, tz="America/Edmonton"))
        return recs

    def test_recordToEvent(self) -> None:
        """Lift MetaQS host, shell, rc, pid, pwd, and tz into QsEvent.attrs."""
        rec = self._sampleRecs()[1]
        ev = bash.TimelineStore.recordToEvent(rec, account="wade")
        self.assertEqual(ev["stream"], "bash")
        self.assertEqual(ev["event_kind"], "bash_command")
        self.assertEqual(ev["start_epoch_ms"], ev["end_epoch_ms"])
        self.assertEqual(ev["entity_ref"], "peridot:Carolyn")
        self.assertEqual(ev["text_body"], "pytest -q")
        self.assertIn("failed", ev["tags"])
        self.assertEqual(ev["attrs"]["host"], "peridot")
        self.assertEqual(ev["attrs"]["shell"], "Carolyn")
        self.assertEqual(ev["attrs"]["exit_code"], "1")
        self.assertEqual(ev["attrs"]["session_pid"], "4100")
        self.assertEqual(ev["attrs"]["initial_pwd"], "/Users/alice/projects/qs")
        self.assertEqual(ev["attrs"]["local_ts"], "20261219-100500")
        self.assertEqual(ev["attrs"]["tz_assumed"], "America/Edmonton")
        self.assertEqual(ev["payload_json"], "")
        self.assertEqual(proto.EventSchema.residualKeys(ev), {})

    def test_buildSessions(self) -> None:
        """Scope gap-stitched bash_session intervals strictly per (host, shell)."""
        events = [
            bash.TimelineStore.recordToEvent(r, account="wade")
            for r in self._sampleRecs()
        ]
        sessions = bash.TimelineStore.buildSessions(
            events, gap_minutes=30.0, account="wade"
        )
        self.assertEqual(len(sessions), 4)
        p_carolyn = [s for s in sessions if s["entity_ref"] == "peridot:Carolyn"]
        p_todd = [s for s in sessions if s["entity_ref"] == "peridot:Todd"]
        a_carolyn = [s for s in sessions if s["entity_ref"] == "amethyst2:Carolyn"]
        self.assertEqual(len(p_carolyn), 2)
        self.assertEqual(len(p_todd), 1)
        self.assertEqual(len(a_carolyn), 1)
        self.assertEqual(p_carolyn[0]["metrics"]["command_count"], 2.0)
        self.assertEqual(p_carolyn[0]["metrics"]["duration_sec"], 300.0)
        self.assertEqual(p_carolyn[0]["metrics"]["failed_count"], 1.0)
        self.assertEqual(p_carolyn[0]["attrs"]["session_pid"], "4100")
        self.assertEqual(p_carolyn[1]["metrics"]["command_count"], 1.0)

    def test_upsertRecords(self) -> None:
        """Write verified unified .pbl.gz and .jsonl ledgers with zero residuals."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            store = bash.TimelineStore(paths=paths, account="wade", day_format="both")
            res = store.upsertRecords(self._sampleRecs())
            self.assertEqual(res["days_updated"], 1)
            self.assertEqual(res["commands_added"], 5)
            self.assertEqual(res["sessions_written"], 4)

            pbl_p = store.day_ledger.dayPath("2026-12-19", "pbl.gz")
            js_p = store.day_ledger.dayPath("2026-12-19", "jsonl")
            self.assertTrue(pbl_p.is_file())
            self.assertTrue(js_p.is_file())

            ver = proto.EventFrameStore.verifyFile(pbl_p)
            self.assertTrue(ver["ok"])
            self.assertEqual(ver["frame_count"], 9)

            pb_evs = proto.EventFrameStore.readEvents(pbl_p, as_day_record=False)
            js_evs = [
                json.loads(ln)
                for ln in js_p.read_text(encoding="utf-8").splitlines()
                if ln.strip()
            ]
            self.assertEqual(
                [e["event_id"] for e in pb_evs], [e["event_id"] for e in js_evs]
            )
            for ev in pb_evs:
                self.assertEqual(proto.EventSchema.residualKeys(ev), {})

    def test_upsertRecords_dedup(self) -> None:
        """Deduplicate event_id on repeat upserts with zero duplicate writes."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            store = bash.TimelineStore(paths=paths, account="wade")
            recs = self._sampleRecs()
            r1 = store.upsertRecords(recs)
            r2 = store.upsertRecords(recs)
            self.assertEqual(r1["commands_added"], 5)
            self.assertEqual(r2["commands_added"], 0)
            self.assertEqual(r2["commands_deduplicated"], 5)
            self.assertEqual(store.stats()["command_count"], 5)
            self.assertEqual(store.stats()["session_count"], 4)

    def test_search(self) -> None:
        """Filter search by host, shell, legacy terminal alias, pwd, and failed."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            store = bash.TimelineStore(paths=paths, account="wade")
            store.upsertRecords(self._sampleRecs())

            by_fail = store.search(failed_only=True)
            self.assertEqual(by_fail["total_matched"], 1)
            self.assertEqual(by_fail["matches"][0]["session_pid"], 4100)
            self.assertEqual(by_fail["matches"][0]["shell"], "Carolyn")

            by_shell = store.search(host="amethyst2", shell="Carolyn")
            self.assertEqual(by_shell["total_matched"], 1)
            self.assertTrue("[REDACTED:" in by_shell["matches"][0]["command"])
            self.assertEqual(by_shell["matches"][0]["initial_pwd"], "/srv/ai")

            by_alias = store.search(host="peridot", terminal="Todd")
            self.assertEqual(by_alias["total_matched"], 1)
            self.assertEqual(by_alias["matches"][0]["primary_verb"], "git")

            by_pwd = store.search(pattern=r"/projects/hcip")
            self.assertEqual(by_pwd["total_matched"], 1)
            self.assertEqual(by_pwd["matches"][0]["shell"], "Todd")

    def test_rebuildIndex(self) -> None:
        """Rebuild index.json exposing top_shells, hosts, verbs, and counts."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            store = bash.TimelineStore(paths=paths, account="wade")
            store.upsertRecords(self._sampleRecs())
            store.indexPath().unlink()
            rebuilt = store.stats()
            self.assertEqual(rebuilt["command_count"], 5)
            self.assertEqual(rebuilt["session_count"], 4)
            self.assertEqual(rebuilt["failed_count"], 1)
            self.assertEqual(rebuilt["redacted_commands"], 1)
            self.assertEqual(rebuilt["hosts"], {"amethyst2": 1, "peridot": 4})
            self.assertEqual(rebuilt["top_shells"][0]["shell"], "peridot:Carolyn")
            self.assertEqual(rebuilt["top_shells"][0]["count"], 3)

    def test_stats_filtered(self) -> None:
        """Filter stats(host=..., shell=...) without mutating unified index.json."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            store = bash.TimelineStore(paths=paths, account="wade")
            store.upsertRecords(self._sampleRecs())

            st_h = store.stats(host="peridot")
            self.assertEqual(st_h["host_filter"], "peridot")
            self.assertEqual(st_h["command_count"], 4)
            self.assertEqual(st_h["session_count"], 3)

            st_hs = store.stats(host="peridot", shell="Carolyn")
            self.assertEqual(st_hs["shell_filter"], "carolyn")
            self.assertEqual(st_hs["command_count"], 3)
            self.assertEqual(st_hs["session_count"], 2)
            self.assertEqual(store.loadIndex()["command_count"], 5)

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps TimelineStore cleanly."""
        importlib.import_module("mxy.qs.streams.bash.TimelineStore")
        self.assertTrue(isinstance(bash.TimelineStore, type))

    def test_recordToEvent_v2(self) -> None:
        """Lift v2 dur_ms interval, cwd, inside_emacs, and ssh with 0 residuals."""
        sample = (
            '{"v":2,"event":"cmd","ts":1797694205.25,"iso":"2026-12-19T08:30:05-0700",'
            '"host":"peridot","shell":"Carolyn","user":"wmh","pid":4242,"rc":0,'
            '"dur_ms":1450,"pwd":"/Users/alice/projects/qs","cmd":"pytest -q",'
            '"inside_emacs":"29.4,comint","ssh":"10.0.0.1 5555 10.0.0.2 22"}\n'
        )
        rec = list(bash.HistoryParser.iterText(sample))[0]
        ev = bash.TimelineStore.recordToEvent(rec, account="peridot")
        self.assertEqual(ev["start_epoch_ms"], 1797694205250)
        self.assertEqual(ev["end_epoch_ms"], 1797694206700)
        self.assertEqual(ev["metrics"]["duration_ms"], 1450.0)
        self.assertEqual(ev["attrs"]["cwd"], "/Users/alice/projects/qs")
        self.assertEqual(ev["attrs"]["inside_emacs"], "29.4,comint")
        self.assertEqual(ev["attrs"]["ssh"], "10.0.0.1 5555 10.0.0.2 22")
        self.assertEqual(ev["attrs"]["format_kind"], "metaqs_v2")
        self.assertEqual(ev["payload_json"], "")
        self.assertEqual(proto.EventSchema.residualKeys(ev), {})

    def test_upsertRecords_host(self) -> None:
        """Subclass BaseTimelineStore, store under stream/bash/<host>, search v2."""
        self.assertTrue(issubclass(bash.TimelineStore, streams.BaseTimelineStore))
        sample = (
            '{"v":2,"event":"cmd","ts":1797694205.0,"iso":"2026-12-19T08:30:05-0700",'
            '"host":"peridot","shell":"Carolyn","user":"wmh","pid":5100,"rc":0,'
            '"dur_ms":250,"pwd":"/Users/alice/projects/qs","cmd":"make -C qs test",'
            '"inside_emacs":"29.4","ssh":"10.0.0.1 55 10.0.0.2 22"}\n'
        )
        recs = list(bash.HistoryParser.iterText(sample))
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            store = bash.TimelineStore(paths=paths, scope="peridot")
            self.assertEqual(store.store_root, paths.streamDir("bash", "peridot"))
            self.assertTrue(
                store.store_root.as_posix().endswith("qs/data/stream/bash/peridot")
            )
            res = store.upsertRecords(recs)
            self.assertEqual(res["scope"], "peridot")
            self.assertEqual(res["commands_added"], 1)

            pbl_p = store.day_ledger.dayPath("2026-12-19", "pbl.gz")
            evs = proto.EventFrameStore.readEvents(pbl_p, as_day_record=False)
            for ev in evs:
                self.assertEqual(proto.EventSchema.residualKeys(ev), {})

            hits = store.search(pattern="make -C qs")
            self.assertEqual(hits["total_matched"], 1)
            hit = hits["matches"][0]
            self.assertEqual(hit["duration_ms"], 250)
            self.assertEqual(hit["cwd"], "/Users/alice/projects/qs")
            self.assertEqual(hit["inside_emacs"], "29.4")
            self.assertEqual(hit["ssh"], "10.0.0.1 55 10.0.0.2 22")


if __name__ == "__main__":
    unittest.main()
