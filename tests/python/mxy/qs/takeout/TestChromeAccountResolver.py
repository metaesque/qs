#!/usr/bin/env python3
"""Offline unit tests for mxy.qs.takeout.ChromeAccountResolver."""

import importlib
import json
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

from mxy import qs  # noqa: E402  # Paths
from mxy.qs import takeout  # noqa: E402  # ChromeAccountResolver


class TestChromeAccountResolver(unittest.TestCase):
    """Verify Chrome Local State, Preferences, and accounts.json slot mapping."""

    @staticmethod
    def _seedFixture(base: Path) -> Tuple[qs.Paths, Path, Path]:
        """Create synthetic workspace, Chrome User Data, and accounts.json."""
        ws_root = (base / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (ws_root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        mxy_root = (base / "metaxy").resolve()
        cfg_path = mxy_root / "local" / "config" / "accounts.json"
        cfg_path.parent.mkdir(parents=True, exist_ok=True)

        chrome_dir = (base / "Chrome").resolve()
        (chrome_dir / "Default").mkdir(parents=True, exist_ok=True)
        (chrome_dir / "Profile 1").mkdir(parents=True, exist_ok=True)
        (chrome_dir / "Profile 2").mkdir(parents=True, exist_ok=True)

        local_state = {
            "profile": {
                "info_cache": {
                    "Default": {
                        "name": "Personal",
                        "user_name": "metawade@gmail.com",
                        "active_time": 1735700000.0,
                    },
                    "Profile 1": {
                        "name": "Holst Consulting",
                        "user_name": "wade@holst.ca",
                        "active_time": 1735710000.0,
                    },
                    "Profile 2": {
                        "name": "Secondary",
                        "user_name": "iltlwp@gmail.com",
                        "active_time": 1735600000.0,
                    },
                }
            }
        }
        (chrome_dir / "Local State").write_text(
            json.dumps(local_state), encoding="utf-8"
        )
        (chrome_dir / "Default" / "Preferences").write_text(
            json.dumps(
                {
                    "profile": {"name": "Personal"},
                    "account_info": [
                        {"email": "metawade@gmail.com", "full_name": "Wade"},
                        {"email": "shared@example.com", "full_name": "Shared"},
                    ],
                }
            ),
            encoding="utf-8",
        )
        (chrome_dir / "Profile 1" / "Preferences").write_text(
            json.dumps(
                {
                    "profile": {"name": "Holst Consulting"},
                    "account_info": [
                        {"email": "wade@holst.ca", "full_name": "Wade Holst"},
                        {"email": "metawade@gmail.com", "full_name": "Wade"},
                    ],
                }
            ),
            encoding="utf-8",
        )
        (chrome_dir / "Profile 2" / "Preferences").write_text(
            json.dumps(
                {
                    "profile": {"name": "Secondary"},
                    "account_info": [
                        {"email": "iltlwp@gmail.com", "full_name": "ILTLWP"},
                    ],
                }
            ),
            encoding="utf-8",
        )
        env = {"METAXY_ROOT": str(mxy_root), "HOME": str(base / "home")}
        paths = qs.Paths(projectsRoot=ws_root, environ=env)
        return paths, chrome_dir, cfg_path

    def test_takeoutUrl(self) -> None:
        """Build /u/{slot}/ URLs and reject negative integer slots."""
        res_cls = takeout.ChromeAccountResolver
        self.assertEqual(
            res_cls.takeoutUrl(0), "https://takeout.google.com/u/0/"
        )
        self.assertEqual(
            res_cls.takeoutUrl(2), "https://takeout.google.com/u/2/"
        )
        with self.assertRaises(ValueError):
            res_cls.takeoutUrl(-1)

    def test_defaultChromeDir(self) -> None:
        """Resolve macOS, Linux, and env-overridden Chrome User Data roots."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            fake_home = base / "home"
            mac_dir = takeout.ChromeAccountResolver.defaultChromeDir(
                environ={"HOME": str(fake_home)}, platform_name="darwin"
            )
            self.assertEqual(
                mac_dir,
                (
                    fake_home
                    / "Library"
                    / "Application Support"
                    / "Google"
                    / "Chrome"
                ).resolve(),
            )
            linux_dir = takeout.ChromeAccountResolver.defaultChromeDir(
                environ={"HOME": str(fake_home)}, platform_name="linux"
            )
            self.assertEqual(
                linux_dir, (fake_home / ".config" / "google-chrome").resolve()
            )
            custom = base / "CustomChrome"
            env_dir = takeout.ChromeAccountResolver.defaultChromeDir(
                environ={
                    "HOME": str(fake_home),
                    "WMC_CHROME_USER_DATA_DIR": str(custom),
                },
                platform_name="darwin",
            )
            self.assertEqual(env_dir, custom.resolve())

    def test_defaultConfigPath(self) -> None:
        """Prefer WMC_ACCOUNTS_CONFIG, then METAXY_ROOT/local/config/accounts.json."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            paths, chrome_dir, cfg_path = self._seedFixture(base)
            resolver = takeout.ChromeAccountResolver(
                paths=paths,
                chrome_dir=chrome_dir,
                environ={"METAXY_ROOT": str(base / "metaxy")},
            )
            self.assertEqual(resolver.configPath(), cfg_path)
            self.assertEqual(resolver.chromeDir(), chrome_dir)

            explicit_env = base / "override_accounts.json"
            res_env = takeout.ChromeAccountResolver(
                paths=paths,
                chrome_dir=chrome_dir,
                environ={"WMC_ACCOUNTS_CONFIG": str(explicit_env)},
            )
            self.assertEqual(res_env.configPath(), explicit_env.resolve())

    def test_discoverProfiles(self) -> None:
        """Discover Default and numbered profiles with ordered slot emails."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            paths, chrome_dir, _cfg = self._seedFixture(base)
            resolver = takeout.ChromeAccountResolver(
                paths=paths, chrome_dir=chrome_dir, environ={}
            )
            profs = resolver.discoverProfiles()
            self.assertEqual(
                [p["profile_directory"] for p in profs],
                ["Default", "Profile 1", "Profile 2"],
            )
            self.assertEqual(profs[0]["accounts"][1]["email"], "shared@example.com")
            self.assertEqual(profs[0]["accounts"][1]["authuser_slot"], 1)

    def test_resolveEmail_chrome(self) -> None:
        """Prefer primary synced profile when an email appears in two profiles."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            paths, chrome_dir, _cfg = self._seedFixture(base)
            resolver = takeout.ChromeAccountResolver(
                paths=paths, chrome_dir=chrome_dir, environ={}
            )
            m_row = resolver.resolveEmail("metawade@gmail.com")
            self.assertEqual(m_row["profile_directory"], "Default")
            self.assertEqual(m_row["profile_display_name"], "Personal")
            self.assertEqual(m_row["authuser_slot"], 0)
            self.assertEqual(
                m_row["takeout_url"], "https://takeout.google.com/u/0/"
            )

            w_row = resolver.resolveEmail("WADE@holst.ca")
            self.assertEqual(w_row["profile_directory"], "Profile 1")
            self.assertEqual(w_row["authuser_slot"], 0)

            s_row = resolver.resolveEmail("shared@example.com")
            self.assertEqual(s_row["profile_directory"], "Default")
            self.assertEqual(s_row["authuser_slot"], 1)
            self.assertEqual(
                s_row["takeout_url"], "https://takeout.google.com/u/1/"
            )

    def test_resolveEmail_override(self) -> None:
        """Merge METAXY_ROOT/local/config/accounts.json slot and alias overrides."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            paths, chrome_dir, cfg_path = self._seedFixture(base)
            cfg_path.write_text(
                json.dumps(
                    {
                        "accounts": {
                            "metawade@gmail.com": {
                                "profile_directory": "Profile 1",
                                "authuser_slot": 1,
                                "aliases": ["metawade"],
                            },
                            "headless@holst.ca": {
                                "profile_directory": "Profile 9",
                                "profile_display_name": "Headless Vault",
                                "authuser_slot": 2,
                            },
                        }
                    }
                ),
                encoding="utf-8",
            )
            resolver = takeout.ChromeAccountResolver(
                paths=paths,
                chrome_dir=chrome_dir,
                environ={"METAXY_ROOT": str(base / "metaxy")},
            )
            via_alias = resolver.resolveEmail("metawade")
            self.assertEqual(via_alias["email"], "metawade@gmail.com")
            self.assertEqual(via_alias["profile_directory"], "Profile 1")
            self.assertEqual(via_alias["authuser_slot"], 1)
            self.assertEqual(
                via_alias["takeout_url"], "https://takeout.google.com/u/1/"
            )
            self.assertEqual(via_alias["source"], "chrome+override")

            headless = resolver.resolveEmail("headless@holst.ca")
            self.assertEqual(headless["profile_directory"], "Profile 9")
            self.assertEqual(headless["profile_display_name"], "Headless Vault")
            self.assertEqual(headless["authuser_slot"], 2)
            self.assertEqual(headless["source"], "override")

    def test_listAccounts_multi(self) -> None:
        """Deduplicate canonical emails by default and expose all bindings on flag."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            paths, chrome_dir, _cfg = self._seedFixture(base)
            resolver = takeout.ChromeAccountResolver(
                paths=paths, chrome_dir=chrome_dir, environ={}
            )
            deduped = resolver.listAccounts(include_all=False)
            self.assertEqual(len(deduped), 4)
            all_rows = resolver.listAccounts(include_all=True)
            self.assertEqual(len(all_rows), 5)

    def test_resolveEmail_missing(self) -> None:
        """Raise actionable ValueError when account is missing or blank."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            paths, chrome_dir, _cfg = self._seedFixture(base)
            resolver = takeout.ChromeAccountResolver(
                paths=paths, chrome_dir=chrome_dir, environ={}
            )
            with self.assertRaises(ValueError):
                resolver.resolveEmail("")
            with self.assertRaises(ValueError):
                resolver.resolveEmail("nobody@nowhere.invalid")

    def test_formatTable(self) -> None:
        """Render <=80-column account summary table without overflowing width."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            paths, chrome_dir, _cfg = self._seedFixture(base)
            resolver = takeout.ChromeAccountResolver(
                paths=paths, chrome_dir=chrome_dir, environ={}
            )
            rendered = resolver.formatTable(resolver.listAccounts())
            self.assertTrue("wade@holst.ca" in rendered, rendered[:120])
            self.assertTrue("/u/0" in rendered, rendered[:120])
            for ln in rendered.splitlines():
                self.assertLessEqual(len(ln), 80, ln)

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps ChromeAccountResolver cleanly."""
        importlib.import_module("mxy.qs.takeout.ChromeAccountResolver")
        self.assertTrue(isinstance(takeout.ChromeAccountResolver, type))


if __name__ == "__main__":
    unittest.main()
