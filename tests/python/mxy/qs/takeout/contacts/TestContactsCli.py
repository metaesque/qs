"""Offline 1:1 unit tests for mxy.qs.takeout.contacts.ContactsCli."""

import argparse
import contextlib
import importlib
import io
import json
from pathlib import Path
import tempfile
import unittest

from mxy import qs  # Paths
from mxy.qs import cli  # StreamRegistry
from mxy.qs.takeout import contacts  # ContactsCli


class TestContactsCli(unittest.TestCase):
    """Single-SUT tests covering ContactsCli parsing, formatting, and execution."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths and CAS root inside a resolved temp dir."""
        base = Path(tmp).resolve()
        root = (base / "projects").resolve()
        cas_root = (base / "cas_store").resolve()
        cas_root.mkdir(parents=True, exist_ok=True)
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, archiveRoot=cas_root, environ={})

    @staticmethod
    def _seedSnapshot(paths: qs.Paths, account: str, snap: str) -> None:
        """Write a Takeout/Contacts/All Contacts.vcf snapshot on disk."""
        c_dir = paths.takeoutDir(account, snap) / "Contacts"
        c_dir.mkdir(parents=True, exist_ok=True)
        (c_dir / "All Contacts.vcf").write_bytes(
            b"BEGIN:VCARD\r\n"
            b"VERSION:3.0\r\n"
            b"UID:uid-cli-1\r\n"
            b"FN:Ada Lovelace\r\n"
            b"ORG:Metaxy Research\r\n"
            b"TITLE:Architect\r\n"
            b"EMAIL;TYPE=WORK:ada@example.org\r\n"
            b"TEL;TYPE=CELL:(403) 555-0101\r\n"
            b"REV:2026-12-20T10:00:00Z\r\n"
            b"END:VCARD\r\n"
        )

    @staticmethod
    def _parse(argv: list) -> argparse.Namespace:
        """Parse CLI arguments through ContactsCli.configureParser."""
        parser = argparse.ArgumentParser()
        sub = parser.add_subparsers(dest="subcommand")
        contacts.ContactsCli.configureParser(sub)
        return parser.parse_args(argv)

    def test_configureParser(self) -> None:
        """Register all five contacts subcommands with expected defaults."""
        args_in = self._parse(["contacts", "ingest", "--dry-run", "--json"])
        self.assertEqual(args_in.contacts_cmd, "ingest")
        self.assertTrue(args_in.dry_run)
        self.assertTrue(args_in.json)

        args_lk = self._parse(["contacts", "lookup", "--email", "ada@example.org"])
        self.assertEqual(args_lk.contacts_cmd, "lookup")
        self.assertEqual(args_lk.email, "ada@example.org")

        args_sr = self._parse(["contacts", "search", "metaxy", "-n", "5"])
        self.assertEqual(args_sr.pattern, "metaxy")
        self.assertEqual(args_sr.limit, 5)

    def test_formatIngest(self) -> None:
        """Render <=80-col ingest summary table with Output receipt lines."""
        txt = contacts.ContactsCli.formatIngest(
            {
                "account": "wade@hq.example.com",
                "snapshots_selected": ["20261220"],
                "raw": {"stored": 3, "novel": 2, "dedup": 1, "photos_archived": 1, "deleted_monoliths": 0},
                "intermediary": {
                    "index": {"person_count": 2, "email_index_count": 3, "phone_index_count": 2}
                },
                "output_rel_paths": ["qs/data/stream/contacts/wade@hq.example.com/index.json"],
            }
        )
        self.assertTrue("[CONTACTS INGEST]" in txt, txt)
        self.assertTrue("Output: qs/data/stream/contacts/wade@hq.example.com/index.json" in txt, txt)
        for ln in txt.splitlines():
            if not ln.startswith("Output: "):
                self.assertLessEqual(len(ln), 80, ln)

    def test_formatStats(self) -> None:
        """Render <=80-col Tier-1 and Tier-2 Contacts status table."""
        txt = contacts.ContactsCli.formatStats(
            {
                "account": "wade@hq.example.com",
                "tier1": {"pack_records": 5, "pack_shards": 1},
                "tier2": {
                    "person_count": 4,
                    "email_index_count": 6,
                    "phone_index_count": 3,
                    "photo_count": 2,
                    "ingested_snapshots": ["20261220"],
                },
                "day_count": 2,
            }
        )
        self.assertTrue("[CONTACTS STATS]" in txt, txt)
        for ln in txt.splitlines():
            self.assertLessEqual(len(ln), 80, ln)

    def test_formatLookup(self) -> None:
        """Render both matched person and not-found lookup tables cleanly."""
        miss = contacts.ContactsCli.formatLookup({"query": "x@ex.org", "person": None})
        self.assertTrue("Not found" in miss, miss)
        hit = contacts.ContactsCli.formatLookup(
            {
                "query": "ada@example.org",
                "person": {
                    "person_id": "person_1234567890ab",
                    "fn": "Ada Lovelace",
                    "emails": [{"email": "ada@example.org"}],
                    "phones": [{"e164": "+14035550101"}],
                    "org": ["Metaxy"],
                    "title": "Architect",
                    "photo_refs": [],
                },
            }
        )
        self.assertTrue("Ada Lovelace" in hit, hit)
        self.assertTrue("+14035550101" in hit, hit)

    def test_formatSearch(self) -> None:
        """Render empty and populated regex search result tables <=80 cols."""
        empty = contacts.ContactsCli.formatSearch({"pattern": "none", "matches": []})
        self.assertTrue("Matches" in empty, empty)
        filled = contacts.ContactsCli.formatSearch(
            {
                "pattern": "ada",
                "matches": [
                    {
                        "person_id": "person_1234567890ab",
                        "fn": "Ada Lovelace",
                        "emails": [{"email": "ada@example.org"}],
                        "phones": [],
                    }
                ],
            }
        )
        self.assertTrue("person_1234567890ab" in filled, filled)
        for ln in filled.splitlines():
            self.assertLessEqual(len(ln), 80, ln)

    def test_formatReconstruct(self) -> None:
        """Render reconstruct verification summary with optional Output receipt."""
        txt = contacts.ContactsCli.formatReconstruct(
            {
                "ok": True,
                "verify_only": False,
                "contact_count": 2,
                "expected_count": 2,
                "bytes_written": 420,
                "output_rel_path": "qs/data/rebuilt.vcf",
            }
        )
        self.assertTrue("OK" in txt, txt)
        self.assertTrue("Output: qs/data/rebuilt.vcf" in txt, txt)

    def test_formatReconstruct_tree(self) -> None:
        """Render <=80-col tree reconstruct summary with VCF and CAS sidecars."""
        txt = contacts.ContactsCli.formatReconstruct(
            {
                "ok": True,
                "verify_only": False,
                "contact_count": 3,
                "expected_count": 3,
                "vcf_count": 3,
                "empty_vcf_count": 1,
                "sidecars_restored": 2,
                "sidecars_expected": 2,
                "bytes_written": 1024,
                "output_rel_path": "qs/data/rebuilt_contacts",
            }
        )
        self.assertTrue("VCFs (Empty)" in txt, txt)
        self.assertTrue("Sidecars CAS" in txt, txt)
        for ln in txt.splitlines():
            if not ln.startswith("Output: "):
                self.assertLessEqual(len(ln), 80, ln)

    def test_runCli_ingest(self) -> None:
        """Execute contacts ingest and stats end-to-end with JSON output."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedSnapshot(paths, "wade@hq.example.com", "20261220-100000")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = contacts.ContactsCli.runCli(
                    paths,
                    self._parse(["contacts", "ingest", "--account", "wade@hq.example.com", "--json"]),
                )
            self.assertEqual(rc, 0)
            data = json.loads(buf.getvalue())
            self.assertEqual(data["intermediary"]["person_count"], 1)

            buf2 = io.StringIO()
            with contextlib.redirect_stdout(buf2):
                rc2 = contacts.ContactsCli.runCli(
                    paths,
                    self._parse(["contacts", "stats", "--account", "wade@hq.example.com", "--json"]),
                )
            self.assertEqual(rc2, 0)
            st = json.loads(buf2.getvalue())
            self.assertEqual(st["tier2"]["person_count"], 1)

    def test_runCli_lookup(self) -> None:
        """Execute contacts lookup by phone and reject missing query flags."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedSnapshot(paths, "wade@hq.example.com", "20261220-100000")
            with contextlib.redirect_stdout(io.StringIO()):
                contacts.ContactsCli.runCli(
                    paths,
                    self._parse(["contacts", "ingest", "--account", "wade@hq.example.com", "--quiet"]),
                )
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = contacts.ContactsCli.runCli(
                    paths,
                    self._parse(
                        ["contacts", "lookup", "--account", "wade@hq.example.com", "--phone", "403-555-0101", "--json"]
                    ),
                )
            self.assertEqual(rc, 0)
            res = json.loads(buf.getvalue())
            self.assertTrue(res["found"])
            self.assertEqual(res["person"]["fn"], "Ada Lovelace")

            buf_err = io.StringIO()
            with contextlib.redirect_stdout(buf_err):
                rc_err = contacts.ContactsCli.runCli(
                    paths, self._parse(["contacts", "lookup", "--account", "wade@hq.example.com"])
                )
            self.assertEqual(rc_err, 1)

    def test_runCli_search(self) -> None:
        """Execute regex search and reconstruct subcommands end-to-end."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedSnapshot(paths, "wade@hq.example.com", "20261220-100000")
            with contextlib.redirect_stdout(io.StringIO()):
                contacts.ContactsCli.runCli(
                    paths,
                    self._parse(["contacts", "ingest", "--account", "wade@hq.example.com", "--quiet"]),
                )
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = contacts.ContactsCli.runCli(
                    paths,
                    self._parse(["contacts", "search", "metaxy", "--account", "wade@hq.example.com", "--json"]),
                )
            self.assertEqual(rc, 0)
            sr = json.loads(buf.getvalue())
            self.assertEqual(sr["count"], 1)

            buf_rc = io.StringIO()
            with contextlib.redirect_stdout(buf_rc):
                rc2 = contacts.ContactsCli.runCli(
                    paths,
                    self._parse(
                        ["contacts", "reconstruct", "--account", "wade@hq.example.com", "--verify-only", "--json"]
                    ),
                )
            self.assertEqual(rc2, 0)
            rec = json.loads(buf_rc.getvalue())
            self.assertTrue(rec["ok"])

    def test_runCli_tree(self) -> None:
        """Ingest multi-label tree and export directory via contacts reconstruct."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            c_dir = paths.takeoutDir("wade@hq.example.com", "20261223-164813") / "Contacts"
            lbl_dir = c_dir / "Family"
            lbl_dir.mkdir(parents=True, exist_ok=True)
            (lbl_dir / "Family.vcf").write_text(
                "BEGIN:VCARD\r\nVERSION:3.0\r\nFN:Ada Lovelace\r\n"
                "EMAIL:ada@example.org\r\nEND:VCARD\r\n",
                encoding="utf-8",
            )
            (lbl_dir / "Ada Lovelace.jpg").write_bytes(b"\xff\xd8\xff\xe0jpeg-cli")

            with contextlib.redirect_stdout(io.StringIO()):
                rc_in = contacts.ContactsCli.runCli(
                    paths,
                    self._parse(["contacts", "ingest", "--account", "wade@hq.example.com", "--quiet"]),
                )
            self.assertEqual(rc_in, 0)

            out_dir = Path(tmp).resolve() / "exported_tree"
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc_out = contacts.ContactsCli.runCli(
                    paths,
                    self._parse([
                        "contacts", "reconstruct",
                        "--account", "wade@hq.example.com",
                        "--output-dir", str(out_dir),
                        "--json",
                    ]),
                )
            self.assertEqual(rc_out, 0)
            rec = json.loads(buf.getvalue())
            self.assertTrue(rec["ok"])
            self.assertEqual(rec["sidecars_restored"], 1)
            self.assertEqual(
                (out_dir / "Family" / "Ada Lovelace.jpg").read_bytes(),
                b"\xff\xd8\xff\xe0jpeg-cli",
            )

    def test_flow_registry(self) -> None:
        """Verify cli.StreamRegistry discovers ContactsCli automatically."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            reg = cli.StreamRegistry(paths=paths)
            self.assertIs(reg.allCliMap().get("contacts"), contacts.ContactsCli)

    def test_flow_export(self) -> None:
        """Keep contacts.ContactsCli bound to the class after submodule import."""
        importlib.import_module("mxy.qs.takeout.contacts.ContactsCli")
        self.assertIsInstance(contacts.ContactsCli, type)
