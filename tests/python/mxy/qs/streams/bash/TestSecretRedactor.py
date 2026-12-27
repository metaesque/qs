#!/usr/bin/env python3
"""Unit tests for mxy.qs.streams.bash.SecretRedactor."""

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

from mxy.qs.streams import bash  # noqa: E402  # SecretRedactor


class TestSecretRedactor(unittest.TestCase):
    """Verify deterministic and idempotent Bash command secret redaction."""

    def test_redact_keys(self) -> None:
        """Verify provider API keys and GitHub tokens are scrubbed cleanly."""
        fake_oa = "sk-proj-" + ("AbCdEf0123456789" * 2)
        fake_gh = "ghp_" + ("9876543210ZyXwVu" * 2)
        cmd = f"curl -H 'X-Key: {fake_oa}' && echo {fake_gh}"
        res = bash.SecretRedactor.redact(cmd)
        self.assertEqual(res["redacted_count"], 2)
        self.assertIn("api_key", res["categories"])
        self.assertFalse(fake_oa in res["text"], res["text"])
        self.assertFalse(fake_gh in res["text"], res["text"])
        self.assertTrue("[REDACTED:api_key]" in res["text"])

    def test_redact_auth(self) -> None:
        """Verify Authorization headers, Bearer tokens, and URL creds scrub."""
        tok = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.payload.sig"
        cmd = (
            f"curl -H 'Authorization: Bearer {tok}' "
            "https://alice:SuperSecret99@api.example.com/v1"
        )
        res = bash.SecretRedactor.redact(cmd)
        self.assertEqual(res["redacted_count"], 2)
        self.assertIn("auth_token", res["categories"])
        self.assertIn("url_cred", res["categories"])
        self.assertFalse(tok in res["text"], res["text"])
        self.assertFalse("SuperSecret99" in res["text"], res["text"])
        self.assertTrue("https://alice:[REDACTED:url_cred]@api.example.com" in res["text"])

    def test_redact_env(self) -> None:
        """Verify secret env vars and CLI flags scrub while keeping $VAR refs."""
        cmd = (
            "export OPENAI_API_KEY='mysecretval123' "
            "DB_PASSWORD=$LIVE_DB_PASS && "
            "psql --password=TopSecret42 && curl -u bob:PassWord77 https://x.test"
        )
        res = bash.SecretRedactor.redact(cmd)
        self.assertEqual(res["redacted_count"], 3)
        self.assertIn("env_secret", res["categories"])
        self.assertIn("cli_secret", res["categories"])
        self.assertTrue("OPENAI_API_KEY='[REDACTED:env_secret]'" in res["text"])
        self.assertTrue("DB_PASSWORD=$LIVE_DB_PASS" in res["text"])
        self.assertTrue("--password=[REDACTED:cli_secret]" in res["text"])
        self.assertTrue("-u bob:[REDACTED:cli_secret]" in res["text"])
        self.assertFalse("mysecretval123" in res["text"])
        self.assertFalse("TopSecret42" in res["text"])
        self.assertFalse("PassWord77" in res["text"])

    def test_redactText(self) -> None:
        """Verify redactText is idempotent across repeated invocations."""
        raw = "AWS_SECRET_ACCESS_KEY=xyz987654321 aws s3 ls"
        once = bash.SecretRedactor.redactText(raw)
        twice = bash.SecretRedactor.redact(once)
        self.assertEqual(twice["text"], once)
        self.assertEqual(twice["redacted_count"], 0)
        self.assertEqual(twice["categories"], [])

    def test_hasSecrets(self) -> None:
        """Verify hasSecrets distinguishes benign commands from secret ones."""
        self.assertFalse(bash.SecretRedactor.hasSecrets("git status -sb"))
        self.assertFalse(bash.SecretRedactor.hasSecrets("mkdir -p /tmp/work"))
        self.assertTrue(
            bash.SecretRedactor.hasSecrets("export MY_TOKEN=abcd1234efgh")
        )

    def test_redactEnvMap(self) -> None:
        """Verify redactEnvMap scrubs sensitive keys and keeps safe keys."""
        cleaned = bash.SecretRedactor.redactEnvMap(
            {
                "PATH": "/usr/bin:/bin",
                "GITHUB_TOKEN": "ghp_" + ("a1b2c3d4e5" * 3),
                "CUSTOM_SECRET": "plain_val",
                "REF_TOKEN": "$EXISTING",
            }
        )
        self.assertEqual(cleaned["PATH"], "/usr/bin:/bin")
        self.assertEqual(cleaned["GITHUB_TOKEN"], "[REDACTED:env_secret]")
        self.assertEqual(cleaned["CUSTOM_SECRET"], "[REDACTED:env_secret]")
        self.assertEqual(cleaned["REF_TOKEN"], "$EXISTING")

    def test_flow_pep549_export(self) -> None:
        """Verify PEP 549 package export unwraps SecretRedactor cleanly."""
        importlib.import_module("mxy.qs.streams.bash.SecretRedactor")
        self.assertTrue(isinstance(bash.SecretRedactor, type))


if __name__ == "__main__":
    unittest.main()
