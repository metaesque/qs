#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.digest.TranscriptExporter."""

import ast
import inspect
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

PROJECT_ROOT = Path(__file__).resolve().parents[6]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy import qs  # noqa: E402  # Paths
from mxy.qs import takeout  # noqa: E402  # Attachment
from mxy.qs.takeout.gemini import catalog, digest, model, store  # noqa: E402  # HeaderCache, TranscriptExporter, Chat, Prompt, Response, Turn, IntermediaryStore


class TestTranscriptExporter(unittest.TestCase):
    """Verify safe paths, disk SHA-256 receipts, 6-tick export, and bounds."""

    @staticmethod
    def _diag(buf: str, needle: str, want: bool = True) -> str:
        """Format a bounded 120-char head diagnostic message for assertTrue."""
        verb = "Missing" if want else "Unexpected"
        return f"{verb} {needle!r} in {len(buf)}B (head={buf[ : 120]!r})"

    def test_normSha256(self) -> None:
        """Normalize CRLF/LF digests and reject traversal or absolute paths."""
        te = digest.TranscriptExporter
        self.assertEqual(te.normSha256("a\r\nb\n\n"), te.normSha256("a\nb"))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            ok = te.resolveSafePath(root, "./qs/lib/A.py")
            self.assertEqual(ok, root / "qs" / "lib" / "A.py")
            for unsafe in ("", "/etc/passwd", "~/a.py", "../esc.py", "a\\b.py"):
                self.assertIsNone(te.resolveSafePath(root, unsafe))

    def test_verifyFileBlock(self) -> None:
        """Verify live disk receipts across match, modified, missing, and delete."""
        te = digest.TranscriptExporter
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            f_path = root / "qs" / "mod.py"
            f_path.parent.mkdir(parents=True, exist_ok=True)
            f_path.write_text("class Demo:\n    VAL = 42\n", encoding="utf-8")

            r_ok = te.verifyFileBlock(
                root, "qs/mod.py", ["class Demo:", "    VAL = 42"]
            )
            self.assertEqual(r_ok["status"], te.STATUS_MATCHES_LIVE_DISK)
            r_part = te.verifyFileBlock(
                root, "qs/mod.py PART=1/2", ["    VAL = 42"]
            )
            self.assertEqual(r_part["status"], te.STATUS_MATCHES_LIVE_DISK)
            r_mod = te.verifyFileBlock(root, "qs/mod.py", ["VAL = 99"])
            self.assertEqual(r_mod["status"], te.STATUS_MODIFIED_SINCE_CHAT)
            r_miss = te.verifyFileBlock(root, "qs/missing.py", ["x = 1"])
            self.assertEqual(r_miss["status"], te.STATUS_NOT_ON_DISK)

            p_ok = te.verifyPatchBlock(
                root,
                "qs/mod.py",
                [
                    "@@ replace Demo.VAL",
                    "    VAL = 42",
                    "@@ delete Demo.OLD_ATTR",
                ],
            )
            self.assertEqual(p_ok["status"], te.STATUS_MATCHES_LIVE_DISK)
            line = te.formatReceiptLine(p_ok)
            self.assertTrue("Status: MATCHES_LIVE_DISK" in line, line)
            self.assertTrue("\x60" not in line, line)

    def test_exportChat(self) -> None:
        """Export 6-tick transcript with inline stamps and filter worker chats."""
        te = digest.TranscriptExporter
        f5 = "\x60" * 5
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            for sub in ("bin", "data", "docs", "lib", "tests"):
                (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
            paths = qs.Paths(projectsRoot=root, environ={})
            istore = store.IntermediaryStore(paths, "wade")

            live_rel = "qs/data/live_ok.py"
            (root / live_rel).write_text("X = 7\n", encoding="utf-8")
            att_a = takeout.Attachment(
                href="gemx://spec.md", display_name="spec.md (12.0 KB)"
            )
            att_b = takeout.Attachment(
                href="spec-0123456789abcdef.txt", display_name="spec.md"
            )
            t_rd = model.Turn(
                chat_id="rd_exp_01",
                timestamp_iso="2026-11-29T18:00:00Z",
                timestamp_utc="2026-11-29T18:00:00Z",
                timestamp_epoch=1795975200.0,
                date_ymd="2026-11-29",
                prompt=model.Prompt(
                    "[HIGH]\n\u200bKeep [WMC-KV] prose.\n\u00a0- item\n[WMC-KV t=1 pin=abcdef]",
                    attachments=[att_a, att_b],
                ),
                response=model.Response(
                    "Prose holds.\n\n"
                    f"{f5}text\n[FILE:{live_rel}]\nX = 7\n[/FILE:{live_rel}]\n"
                    "[TODO]\n- Keep todo\n[/TODO]\n"
                    f"{f5}"
                ),
                turn_index=1,
                thinking_markdown="- Hidden trace",
            )
            c_rd = model.Chat("rd_exp_01", account="wade", turns=[t_rd])
            t_wk = model.Turn(
                chat_id="wk_exp_01",
                timestamp_iso="2026-11-29T19:00:00Z",
                timestamp_utc="2026-11-29T19:00:00Z",
                timestamp_epoch=1795978800.0,
                date_ymd="2026-11-29",
                prompt=model.Prompt(
                    "### MISSION: COMPLETE VERBATIM TRANSCRIPTION OF PART 01"
                ),
                response=model.Response("00:01 Line.\n[Canary: PART_01_INTACT]"),
                turn_index=1,
            )
            c_wk = model.Chat("wk_exp_01", account="wade", turns=[t_wk])
            istore.upsertChats([c_rd, c_wk])

            cat_res = te.exportCatalog(paths, account="wade")
            self.assertEqual(cat_res["exported_count"], 1)
            self.assertEqual(cat_res["skipped_by_archetype"].get("worker"), 1)
            out_p = paths.chatAnalysisDir("rd_exp_01") / "transcript.md"
            doc = out_p.read_text(encoding="utf-8")
            for needle in (
                "Keep [WMC-KV] prose.",
                "- **Turn Files:** spec.md (12.0 KB)",
                "MATCHES_LIVE_DISK",
                "- Keep todo",
            ):
                self.assertTrue(needle in doc, self._diag(doc, needle))
            for bad in ("pin=abcdef", "Hidden trace", "\u200b", "\u00a0"):
                self.assertTrue(
                    bad not in doc, self._diag(doc, bad, want=False)
                )

    def test_exportCatalog(self) -> None:
        """Resolve suffix and sprint_id selectors and pre-filter hydration."""
        te = digest.TranscriptExporter
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            for sub in ("bin", "data", "docs", "lib", "tests"):
                (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
            paths = qs.Paths(projectsRoot=root, environ={})
            istore = store.IntermediaryStore(paths, "wade")
            t_a = model.Turn(
                chat_id="f4b3e02ba6375af9",
                timestamp_iso="2026-12-01T10:00:00Z",
                timestamp_utc="2026-12-01T10:00:00Z",
                timestamp_epoch=1796119200.0,
                date_ymd="2026-12-01",
                prompt=model.Prompt("Target chat"),
                response=model.Response("Target response"),
                turn_index=1,
            )
            t_b = model.Turn(
                chat_id="1111222233334444",
                timestamp_iso="2026-12-02T10:00:00Z",
                timestamp_utc="2026-12-02T10:00:00Z",
                timestamp_epoch=1796205600.0,
                date_ymd="2026-12-02",
                prompt=model.Prompt("Unselected chat"),
                response=model.Response("Unselected response"),
                turn_index=1,
            )
            istore.upsertChats(
                [
                    model.Chat("f4b3e02ba6375af9", account="wade", turns=[t_a]),
                    model.Chat("1111222233334444", account="wade", turns=[t_b]),
                ]
            )
            sp_dir = root / "tasks" / "data" / "sprints"
            sp_dir.mkdir(parents=True, exist_ok=True)
            (sp_dir / "BRIDGE-HARDEN.json").write_text(
                json.dumps(
                    {
                        "sprint_id": "BRIDGE-HARDEN",
                        "status": "RUNNING",
                        "chat_scope": "/u/1/app/f4b3e02ba6375af9",
                    }
                ),
                encoding="utf-8",
            )
            hydrated_ids = []
            orig_hydrate = catalog.HeaderCache.hydrateChat

            def spy_hydrate(p_arg, acct_arg, cid_arg):
                hydrated_ids.append(cid_arg)
                return orig_hydrate(p_arg, acct_arg, cid_arg)

            with mock.patch.object(
                catalog.HeaderCache, "hydrateChat", side_effect=spy_hydrate
            ):
                res_sfx = te.exportCatalog(paths, chat_ids=["a6375af9"])
            self.assertEqual(res_sfx["exported_count"], 1)
            self.assertEqual(hydrated_ids, ["f4b3e02ba6375af9"])

            res_sid = te.exportCatalog(paths, chat_ids=["BRIDGE-HARDEN"])
            self.assertEqual(res_sid["exported_count"], 1)
            self.assertEqual(res_sid["items"][0]["chat_id"], "f4b3e02ba6375af9")

            with self.assertRaisesRegex(
                ValueError, "Unknown archived chat selector"
            ):
                te.exportCatalog(paths, chat_ids=["missing_selector"])

    def test_debloatResponseMd(self) -> None:
        """Stub large pre-GemX named file fences and preserve short snippets."""
        te = digest.TranscriptExporter
        f3 = "\x60" * 3
        legacy_body = "\n".join(f"line_{i} = {i}" for i in range(30))
        raw = (
            "#### File 1: demo_script.py\n\n"
            f"{f3}python\n{legacy_body}\n{f3}\n\n"
            f"{f3}python\nx = 1\n{f3}"
        )
        with tempfile.TemporaryDirectory() as tmp:
            out, recs = te.debloatResponseMd(raw, Path(tmp).resolve())
        self.assertEqual(recs, [])
        self.assertTrue(
            "LEGACY FENCED BLOCK ELIDED: file=demo_script.py" in out,
            self._diag(out, "LEGACY FENCED BLOCK ELIDED"),
        )
        self.assertTrue("x = 1" in out, self._diag(out, "x = 1"))

    def test_flow_ast_granularity_bounds(self) -> None:
        """Verify TranscriptExporter honors AST <=650L class and <=65L methods."""
        src = Path(
            inspect.getsourcefile(digest.TranscriptExporter) or ""
        ).read_text(encoding="utf-8")
        tree = ast.parse(src)
        pub_methods = 0
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and node.end_lineno:
                self.assertLessEqual(
                    node.end_lineno - node.lineno + 1, 650, node.name
                )
        for node in ast.walk(tree):
            if (
                isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                and node.end_lineno
            ):
                self.assertLessEqual(
                    node.end_lineno - node.lineno + 1, 65, node.name
                )
                if not node.name.startswith("_"):
                    pub_methods += 1
        self.assertLessEqual(pub_methods, 12)


if __name__ == "__main__":
    unittest.main()
