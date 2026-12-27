#!/usr/bin/env python3
"""Unit tests for mxy.qs.streams.bash.CommandClassifier."""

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

from mxy.qs.streams import bash  # noqa: E402  # CommandClassifier


class TestCommandClassifier(unittest.TestCase):
    """Verify quote-aware pipeline splitting, wrapper stripping, and scoring."""

    def test_splitPipeline(self) -> None:
        """Verify splitPipeline respects quotes and line continuations."""
        cmd = "grep 'a|b;c' log.txt | sort -u && echo \"done && ok\""
        segs = bash.CommandClassifier.splitPipeline(cmd)
        self.assertEqual(len(segs), 3)
        self.assertEqual(segs[0], "grep 'a|b;c' log.txt")
        self.assertEqual(segs[1], "sort -u")
        self.assertEqual(segs[2], 'echo "done && ok"')

        cont = "python3 \\\n  script.py | jq ."
        self.assertEqual(len(bash.CommandClassifier.splitPipeline(cont)), 2)

    def test_stripWrappers(self) -> None:
        """Verify stripWrappers removes env vars and sudo/timeout/nice prefixes."""
        rest, meta = bash.CommandClassifier.stripWrappers(
            ["FOO=1", "sudo", "-u", "root", "timeout", "30", "/usr/bin/git", "push"]
        )
        self.assertEqual(rest, ["/usr/bin/git", "push"])
        self.assertTrue(meta["is_sudo"])
        self.assertEqual(meta["wrappers"], ["sudo", "timeout"])
        self.assertEqual(meta["env_vars"], ["FOO"])

    def test_extractVerbs(self) -> None:
        """Verify extractVerbs resolves basenames across piped commands."""
        verbs = bash.CommandClassifier.extractVerbs(
            "FOO=bar /usr/bin/env python3 app.py | grep ERR | wc -l"
        )
        self.assertEqual(verbs, ["python3", "grep", "wc"])

    def test_classify_vcs(self) -> None:
        """Verify classify extracts primary_verb, subcommand, category, and score."""
        res = bash.CommandClassifier.classify("sudo git rebase -i main > out.log")
        self.assertEqual(res["primary_verb"], "git")
        self.assertEqual(res["subcommand"], "rebase")
        self.assertEqual(res["category"], "vcs")
        self.assertTrue(res["is_sudo"])
        self.assertTrue(res["has_redirect"])
        self.assertEqual(res["significance"], 85)

    def test_classify_nav(self) -> None:
        """Verify trivial navigation commands receive low significance score."""
        res = bash.CommandClassifier.classify("cd /tmp")
        self.assertEqual(res["primary_verb"], "cd")
        self.assertEqual(res["category"], "nav")
        self.assertEqual(res["significance"], 20)
        self.assertFalse(res["has_pipe"])

    def test_classify_multiline(self) -> None:
        """Verify multiline Python test invocation classifies as test."""
        res = bash.CommandClassifier.classify("python3 -m unittest\npytest -q")
        self.assertEqual(res["category"], "test")
        self.assertTrue(res["is_multiline"])
        self.assertEqual(res["pipeline_verbs"], ["python3", "pytest"])
        self.assertGreaterEqual(res["significance"], 65)

    def test_flow_pep549_export(self) -> None:
        """Verify PEP 549 package export unwraps CommandClassifier cleanly."""
        importlib.import_module("mxy.qs.streams.bash.CommandClassifier")
        self.assertTrue(isinstance(bash.CommandClassifier, type))


if __name__ == "__main__":
    unittest.main()
