#!/usr/bin/env python3
"""Unit tests for mxy.qs.streams.emacs.BufferScrubber."""

import importlib
from pathlib import Path
import sys
import unittest

PROJECT_ROOT = Path(__file__).resolve().parents[6]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy.qs.streams import emacs  # noqa: E402  # BufferScrubber


class TestBufferScrubber(unittest.TestCase):
    """Verify Emacs buffer/path/cwd scrubbing, target kinds, and modes."""

    def test_scrubBuffer(self) -> None:
        """Scrub sensitive buffer names idempotently while keeping safe names."""
        r_auth = emacs.BufferScrubber.scrubBuffer(".authinfo.gpg")
        self.assertEqual(r_auth["text"], emacs.BufferScrubber.REDACTED_BUFFER)
        self.assertEqual(r_auth["redacted_count"], 1)

        r_again = emacs.BufferScrubber.scrubBuffer(r_auth["text"])
        self.assertEqual(r_again["text"], r_auth["text"])
        self.assertEqual(r_again["redacted_count"], 0)

        r_safe = emacs.BufferScrubber.scrubBuffer("BufferScrubber.py")
        self.assertEqual(r_safe["text"], "BufferScrubber.py")
        self.assertEqual(r_safe["redacted_count"], 0)

    def test_scrubBuffer_temp(self) -> None:
        """Scrub temp, token, and hex-bearing ephemeral buffer names."""
        r_pass = emacs.BufferScrubber.scrubBuffer("*pass-entry*")
        self.assertEqual(r_pass["text"], emacs.BufferScrubber.REDACTED_BUFFER)
        self.assertIn("sensitive_buffer", r_pass["categories"])

        r_tmp = emacs.BufferScrubber.scrubBuffer("#oauth_token_cache.json#")
        self.assertEqual(r_tmp["text"], emacs.BufferScrubber.REDACTED_TEMP)
        self.assertIn("temp_token_buffer", r_tmp["categories"])

        hex_tok = "a1b2c3d4" * 5
        r_hex = emacs.BufferScrubber.scrubBuffer(f"*tmp-{hex_tok}*")
        self.assertFalse(hex_tok in r_hex["text"])
        self.assertTrue("[REDACTED:hex_token]" in r_hex["text"])

    def test_scrubPath(self) -> None:
        """Mask secret filenames and key extensions while keeping parent dir."""
        r_env = emacs.BufferScrubber.scrubPath("/Users/operator/projects/qs/.env.prod")
        self.assertEqual(
            r_env["text"], "/Users/operator/projects/qs/[REDACTED:sensitive_file]"
        )
        self.assertIn("sensitive_file", r_env["categories"])

        r_key = emacs.BufferScrubber.scrubPath("/Users/operator/.ssh/id_ed25519")
        self.assertTrue(r_key["text"].endswith("[REDACTED:sensitive_file]"))
        self.assertFalse("id_ed25519" in r_key["text"])

    def test_scrubPath_tramp(self) -> None:
        """Redact TRAMP remote credentials without breaking path suffix."""
        raw = "/ssh:wade:SuperSecret99@spark1:/srv/ai/run.py"
        res = emacs.BufferScrubber.scrubPath(raw)
        self.assertFalse("SuperSecret99" in res["text"])
        self.assertTrue("[REDACTED:tramp_cred]" in res["text"])
        self.assertTrue(res["text"].endswith("@spark1:/srv/ai/run.py"))

    def test_scrubCommand(self) -> None:
        """Delegate inline secret redaction in command text to SecretRedactor."""
        tok = "ghp_" + ("AbCdEf0123456789" * 2)
        res = emacs.BufferScrubber.scrubCommand(f"shell-command GITHUB_TOKEN={tok}")
        self.assertFalse(tok in res["text"])
        self.assertGreaterEqual(res["redacted_count"], 1)

    def test_inferProject(self) -> None:
        """Prioritize explicit slug, then workspace file path, then buffer."""
        self.assertEqual(
            emacs.BufferScrubber.inferProject(
                file_path="/Users/operator/projects/qs/lib/a.py",
                explicit_project="HCIP_Core",
            ),
            "hcip_core",
        )
        self.assertEqual(
            emacs.BufferScrubber.inferProject(
                file_path="/Users/operator/projects/qs/lib/a.py"
            ),
            "qs",
        )
        self.assertEqual(
            emacs.BufferScrubber.inferProject(buffer_name="*scratch*"),
            "emacs",
        )

    def test_inferProject_cwd(self) -> None:
        """Infer project slug directly from process_dir cwd paths."""
        self.assertEqual(
            emacs.BufferScrubber.inferProject(
                buffer_name="Carolyn",
                cwd="/Users/alice/projects/qs/",
            ),
            "qs",
        )
        self.assertEqual(
            emacs.BufferScrubber.inferProject(
                buffer_name="Shell-1",
                cwd="/Users/alice/projects/hcip/docs/",
            ),
            "hcip",
        )

    def test_classifyMode(self) -> None:
        """Classify explicit major modes, file extensions, and temp buffers."""
        c_org = emacs.BufferScrubber.classifyMode("org-mode")
        self.assertEqual(c_org["category"], "org")
        self.assertEqual(c_org["significance"], 85)

        c_ext = emacs.BufferScrubber.classifyMode("", "app.py", "/src/app.py")
        self.assertEqual(c_ext["major_mode"], "python-mode")
        self.assertEqual(c_ext["category"], "code")

        c_tmp = emacs.BufferScrubber.classifyMode("", "*Messages*", "")
        self.assertEqual(c_tmp["category"], "temp")
        self.assertEqual(c_tmp["significance"], 25)

    def test_classifyMode_targets(self) -> None:
        """Classify process_dir as shell-mode (65) and *Minibuf-* as minibuffer (20)."""
        c_proc = emacs.BufferScrubber.classifyMode(
            "", "Carolyn", "", target_kind="process_dir"
        )
        self.assertEqual(c_proc["major_mode"], "shell-mode")
        self.assertEqual(c_proc["category"], "shell")
        self.assertEqual(c_proc["significance"], 65)

        c_mini = emacs.BufferScrubber.classifyMode(
            "", "*Minibuf-1*", "", target_kind="non_file"
        )
        self.assertEqual(c_mini["major_mode"], "minibuffer-mode")
        self.assertEqual(c_mini["category"], "minibuffer")
        self.assertEqual(c_mini["significance"], 20)

    def test_scrubEntry(self) -> None:
        """Scrub sensitive file entries while preserving inferred project."""
        entry = {
            "buffer": ".env.local",
            "file_path": "/Users/operator/projects/hcip/.env.local",
            "target_kind": "file",
            "major_mode": "sh-mode",
            "command": "find-file",
        }
        cleaned = emacs.BufferScrubber.scrubEntry(entry)
        self.assertEqual(cleaned["buffer"], emacs.BufferScrubber.REDACTED_BUFFER)
        self.assertFalse(".env.local" in cleaned["file_path"])
        self.assertEqual(cleaned["target_kind"], "file")
        self.assertEqual(cleaned["project"], "hcip")
        self.assertGreaterEqual(cleaned["redacted_count"], 2)

    def test_scrubEntry_process(self) -> None:
        """Scrub TRAMP passwords in process_dir cwd and classify as shell."""
        entry = {
            "buffer": "Todd",
            "target_kind": "process_dir",
            "cwd": "/ssh:wmh:Secret42@spark1:/srv/projects/hcip/",
            "file_path": "",
        }
        cleaned = emacs.BufferScrubber.scrubEntry(entry)
        self.assertEqual(cleaned["target_kind"], "process_dir")
        self.assertFalse("Secret42" in cleaned["cwd"])
        self.assertTrue("[REDACTED:tramp_cred]" in cleaned["cwd"])
        self.assertEqual(cleaned["project"], "hcip")
        self.assertEqual(cleaned["major_mode"], "shell-mode")
        self.assertEqual(cleaned["category"], "shell")
        self.assertEqual(cleaned["significance"], 65)

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps BufferScrubber cleanly."""
        importlib.import_module("mxy.qs.streams.emacs.BufferScrubber")
        self.assertTrue(isinstance(emacs.BufferScrubber, type))

    def test_scrubHeading(self) -> None:
        """Scrub tokens from Org headings and mask headings of sensitive buffers."""
        tok = "ghp_" + ("AbCdEf0123456789" * 2)
        r_tok = emacs.BufferScrubber.scrubHeading(f"Rotate GITHUB_TOKEN={tok}")
        self.assertFalse(tok in r_tok["text"])
        self.assertGreaterEqual(r_tok["redacted_count"], 1)

        r_sens = emacs.BufferScrubber.scrubHeading(
            "Personal Credentials", sensitive_context=True
        )
        self.assertEqual(r_sens["text"], emacs.BufferScrubber.REDACTED_HEADING)
        self.assertIn("sensitive_heading", r_sens["categories"])

        r_clean = emacs.BufferScrubber.scrubHeading("Sprint QS-CORE-V2 Plan")
        self.assertEqual(r_clean["text"], "Sprint QS-CORE-V2 Plan")
        self.assertEqual(r_clean["redacted_count"], 0)

    def test_scrubTramp(self) -> None:
        """Strip TRAMP dict passwords and scrub sensitive remote localname paths."""
        res = emacs.BufferScrubber.scrubTramp(
            {
                "method": "SSH",
                "user": "wmh:TopSecret99",
                "host": "spark1",
                "localname": "/srv/app/.env.prod",
            }
        )
        self.assertEqual(res["tramp"]["method"], "ssh")
        self.assertEqual(res["tramp"]["user"], "wmh")
        self.assertEqual(res["tramp"]["host"], "spark1")
        self.assertFalse(".env.prod" in res["tramp"]["localname"])
        self.assertIn("tramp_cred", res["categories"])
        self.assertIn("sensitive_file", res["categories"])

        entry = emacs.BufferScrubber.scrubEntry(
            {
                "buffer": ".env.prod",
                "file_path": "/Users/alice/projects/qs/.env.prod",
                "org_heading": "DB Secrets",
                "tramp": {"method": "ssh", "user": "wmh", "host": "spark1", "localname": "/srv/a.py"},
            }
        )
        self.assertEqual(entry["org_heading"], emacs.BufferScrubber.REDACTED_HEADING)
        self.assertEqual(entry["tramp_host"], "spark1")
        self.assertEqual(entry["tramp_method"], "ssh")


if __name__ == "__main__":
    unittest.main()
