"""Resolves Google emails to Chrome profile directories and /u/N Takeout slots."""

import json
import os
from pathlib import Path
import sys
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from mxy import qs  # Paths
from mxy.core import log  # TextTable


class ChromeAccountResolver:
    """Maps Google accounts across Chrome Local State, Preferences, and overrides."""

    ENV_CHROME_DIR = "WMC_CHROME_USER_DATA_DIR"
    ENV_ALT_CHROME_DIR = "CHROME_USER_DATA_DIR"
    ENV_ACCOUNTS_CONFIG = "WMC_ACCOUNTS_CONFIG"
    TAKEOUT_BASE_URL = "https://takeout.google.com"

    def __init__(
        self,
        paths: Optional[Any] = None,
        chrome_dir: Optional[str | Path] = None,
        config_path: Optional[str | Path] = None,
        environ: Optional[Mapping[str, str]] = None,
        platform_name: Optional[str] = None,
    ) -> None:
        """Bind Paths, Chrome User Data root, and optional accounts.json seam."""
        self._environ: Mapping[str, str] = (
            environ if environ is not None else os.environ
        )
        self.paths = (
            paths
            if paths is not None
            else qs.Paths(environ=self._environ)
        )
        self._platform: str = str(platform_name or sys.platform).lower()
        self._chrome_dir: Path = (
            Path(chrome_dir).expanduser().resolve()
            if chrome_dir is not None
            else self.defaultChromeDir(
                environ=self._environ, platform_name=self._platform
            )
        )
        self._config_path: Path = (
            Path(config_path).expanduser().resolve()
            if config_path is not None
            else self.defaultConfigPath()
        )

    @classmethod
    def takeoutUrl(cls, slot: int) -> str:
        """Build canonical Google Takeout /u/{slot}/ URL for integer slot."""
        idx = int(slot)
        if idx < 0:
            raise ValueError(f"authuser_slot must be >= 0; got {slot!r}")
        return f"{cls.TAKEOUT_BASE_URL}/u/{idx}/"

    @classmethod
    def defaultChromeDir(
        cls,
        environ: Optional[Mapping[str, str]] = None,
        platform_name: Optional[str] = None,
    ) -> Path:
        """Resolve OS-default Chrome User Data directory without Path.cwd()."""
        env = environ if environ is not None else os.environ
        for key in (cls.ENV_CHROME_DIR, cls.ENV_ALT_CHROME_DIR):
            raw = str(env.get(key) or "").strip()
            if raw:
                return Path(raw).expanduser().resolve()
        raw_home = str(env.get("HOME") or "").strip()
        home = Path(raw_home).expanduser() if raw_home else Path.home()
        plat = str(platform_name or sys.platform).lower()
        if plat.startswith("darwin"):
            return (
                home / "Library" / "Application Support" / "Google" / "Chrome"
            ).resolve()
        linux_chrome = (home / ".config" / "google-chrome").resolve()
        if linux_chrome.is_dir():
            return linux_chrome
        chromium = (home / ".config" / "chromium").resolve()
        if chromium.is_dir():
            return chromium
        return linux_chrome

    def defaultConfigPath(self) -> Path:
        """Resolve git-isolated accounts.json path via env or METAXY_ROOT."""
        override = str(
            self._environ.get(self.ENV_ACCOUNTS_CONFIG) or ""
        ).strip()
        if override:
            return Path(override).expanduser().resolve()
        mxy_root = str(self._environ.get("METAXY_ROOT") or "").strip()
        if mxy_root:
            return (
                Path(mxy_root).expanduser()
                / "local"
                / "config"
                / "accounts.json"
            ).resolve()
        sibling_local = (
            self.paths.projects_root / "local" / "config" / "accounts.json"
        )
        if sibling_local.is_file():
            return sibling_local.resolve()
        raw_home = str(self._environ.get("HOME") or "").strip()
        home = Path(raw_home).expanduser() if raw_home else Path.home()
        return (home / ".config" / "wmc" / "accounts.json").resolve()

    def chromeDir(self) -> Path:
        """Return resolved Chrome User Data directory."""
        return self._chrome_dir

    def configPath(self) -> Path:
        """Return resolved optional accounts.json override path."""
        return self._config_path

    @staticmethod
    def _readJsonDict(file_path: Path) -> Dict[str, Any]:
        """Load a UTF-8 JSON object from file_path or return empty dict."""
        if not file_path.is_file():
            return {}
        try:
            loaded = json.loads(file_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        return dict(loaded) if isinstance(loaded, dict) else {}

    @staticmethod
    def _parseOverrideEntry(
        raw_email: str, raw_val: Any
    ) -> Optional[Dict[str, Any]]:
        """Normalize one accounts.json override entry into canonical fields."""
        email = str(raw_email or "").strip().lower()
        if isinstance(raw_val, str):
            pdir = raw_val.strip()
            if not email or not pdir:
                return None
            return {
                "email": email,
                "profile_directory": pdir,
                "profile_display_name": None,
                "authuser_slot": None,
                "aliases": [],
            }
        if not isinstance(raw_val, Mapping):
            return None
        eff_email = str(raw_val.get("email") or email).strip().lower()
        if not eff_email:
            return None
        pdir_raw = (
            raw_val.get("profile_directory")
            or raw_val.get("profile_dir")
            or raw_val.get("profile")
        )
        disp_raw = (
            raw_val.get("profile_display_name")
            or raw_val.get("display_name")
            or raw_val.get("profile_name")
        )
        slot_raw = None
        for s_key in ("authuser_slot", "slot", "authuser", "u"):
            if s_key in raw_val and raw_val[s_key] is not None:
                slot_raw = int(raw_val[s_key])
                break
        if slot_raw is not None and slot_raw < 0:
            raise ValueError(
                f"Negative authuser_slot in accounts.json for {eff_email!r}"
            )
        raw_aliases = raw_val.get("aliases") or ()
        if isinstance(raw_aliases, str):
            raw_aliases = [raw_aliases]
        aliases = [
            str(a).strip().lower()
            for a in raw_aliases
            if str(a).strip()
        ]
        return {
            "email": eff_email,
            "profile_directory": (
                str(pdir_raw).strip() if pdir_raw is not None else None
            ) or None,
            "profile_display_name": (
                str(disp_raw).strip() if disp_raw is not None else None
            ) or None,
            "authuser_slot": slot_raw,
            "aliases": aliases,
        }

    def loadOverrides(self) -> Dict[str, Dict[str, Any]]:
        """Load optional email-keyed account overrides from accounts.json."""
        if not self._config_path.is_file():
            return {}
        raw_text = self._config_path.read_text(encoding="utf-8")
        loaded = json.loads(raw_text)
        out: Dict[str, Dict[str, Any]] = {}
        if isinstance(loaded, list):
            for item in loaded:
                parsed = self._parseOverrideEntry("", item)
                if parsed is not None:
                    out[parsed["email"]] = parsed
            return out
        if not isinstance(loaded, dict):
            raise ValueError(
                f"Expected JSON object or array in {self._config_path}"
            )
        accts_node = loaded.get("accounts")
        if isinstance(accts_node, list):
            for item in accts_node:
                parsed = self._parseOverrideEntry("", item)
                if parsed is not None:
                    out[parsed["email"]] = parsed
            return out
        source_dict = accts_node if isinstance(accts_node, dict) else loaded
        for key, val in source_dict.items():
            if str(key).startswith("_") or key in ("schema_version", "version"):
                continue
            parsed = self._parseOverrideEntry(str(key), val)
            if parsed is not None:
                out[parsed["email"]] = parsed
        return out

    def _profileDirs(
        self, info_cache: Mapping[str, Any]
    ) -> List[str]:
        """Collect sorted candidate Chrome profile directory leaf names."""
        names = {
            str(k).strip()
            for k in info_cache.keys()
            if str(k).strip() and "/" not in str(k) and "\\" not in str(k)
        }
        if self._chrome_dir.is_dir():
            for child in self._chrome_dir.iterdir():
                if not child.is_dir() or child.name.startswith("."):
                    continue
                if child.name == "System Profile" or child.name == "Guest Profile":
                    continue
                if (child / "Preferences").is_file():
                    names.add(child.name)
        return sorted(
            names,
            key=lambda n: (0 if n == "Default" else 1, n),
        )

    @staticmethod
    def _extractProfileEmails(
        cache_entry: Mapping[str, Any], prefs: Mapping[str, Any]
    ) -> Tuple[str, List[Dict[str, Any]]]:
        """Extract display name and ordered account slots for one profile."""
        prefs_prof = prefs.get("profile")
        pref_name = (
            str(prefs_prof.get("name") or "").strip()
            if isinstance(prefs_prof, Mapping)
            else ""
        )
        disp_name = (
            str(cache_entry.get("name") or "").strip()
            or str(cache_entry.get("shortcut_name") or "").strip()
            or pref_name
            or str(cache_entry.get("gaia_name") or "").strip()
        )
        primary_email = str(cache_entry.get("user_name") or "").strip().lower()
        if not primary_email:
            g_svc = (prefs.get("google") or {})
            if isinstance(g_svc, Mapping):
                svc = g_svc.get("services")
                if isinstance(svc, Mapping):
                    primary_email = str(svc.get("username") or "").strip().lower()

        ordered: List[Dict[str, Any]] = []
        seen: set[str] = set()
        acct_list = prefs.get("account_info")
        if isinstance(acct_list, list):
            for item in acct_list:
                if not isinstance(item, Mapping):
                    continue
                em = str(item.get("email") or "").strip().lower()
                if not em or "@" not in em or em in seen:
                    continue
                seen.add(em)
                ordered.append(
                    {
                        "email": em,
                        "full_name": str(item.get("full_name") or "").strip(),
                        "gaia": str(item.get("gaia") or "").strip(),
                    }
                )
        if primary_email and "@" in primary_email and primary_email not in seen:
            ordered.insert(
                0, {"email": primary_email, "full_name": "", "gaia": ""}
            )
        for slot_idx, row in enumerate(ordered):
            row["authuser_slot"] = slot_idx
            row["is_primary"] = (
                row["email"] == primary_email
                if primary_email
                else (slot_idx == 0)
            )
        return disp_name, ordered

    def discoverProfiles(self) -> List[Dict[str, Any]]:
        """Inspect Local State and per-profile Preferences across Chrome."""
        local_state = self._readJsonDict(self._chrome_dir / "Local State")
        prof_root = local_state.get("profile")
        info_cache: Mapping[str, Any] = (
            prof_root.get("info_cache")
            if isinstance(prof_root, Mapping)
            and isinstance(prof_root.get("info_cache"), Mapping)
            else {}
        )
        profiles: List[Dict[str, Any]] = []
        for pdir in self._profileDirs(info_cache):
            c_raw = info_cache.get(pdir)
            cache_entry: Mapping[str, Any] = (
                c_raw if isinstance(c_raw, Mapping) else {}
            )
            prefs = self._readJsonDict(
                self._chrome_dir / pdir / "Preferences"
            )
            if not cache_entry and not prefs:
                continue
            disp_name, accounts = self._extractProfileEmails(cache_entry, prefs)
            try:
                active_ts = float(cache_entry.get("active_time") or 0.0)
            except (TypeError, ValueError):
                active_ts = 0.0
            profiles.append(
                {
                    "profile_directory": pdir,
                    "profile_display_name": disp_name or pdir,
                    "active_time": active_ts,
                    "accounts": accounts,
                }
            )
        return profiles

    @staticmethod
    def _rankCandidate(row: Mapping[str, Any]) -> Tuple[int, int, int, float, str]:
        """Sort key preferring overrides, primary profile owners, and low slots."""
        src = str(row.get("source") or "")
        has_override = 0 if "override" in src else 1
        is_prim = 0 if bool(row.get("is_primary")) else 1
        slot = int(row.get("authuser_slot") or 0)
        active_neg = -float(row.get("active_time") or 0.0)
        pdir = str(row.get("profile_directory") or "")
        return (has_override, is_prim, slot, active_neg, pdir)

    def _mergeOverrides(
        self, profiles: Sequence[Mapping[str, Any]]
    ) -> List[Dict[str, Any]]:
        """Combine discovered Chrome profile bindings with accounts.json rules."""
        overrides = self.loadOverrides()
        prof_by_dir = {
            str(p["profile_directory"]): p for p in profiles
        }
        candidates: List[Dict[str, Any]] = []
        for prof in profiles:
            pdir = str(prof["profile_directory"])
            disp = str(prof["profile_display_name"])
            active_ts = float(prof.get("active_time") or 0.0)
            for acct in prof.get("accounts") or ():
                slot = int(acct["authuser_slot"])
                candidates.append(
                    {
                        "email": str(acct["email"]),
                        "profile_directory": pdir,
                        "profile_display_name": disp,
                        "authuser_slot": slot,
                        "takeout_url": self.takeoutUrl(slot),
                        "is_primary": bool(acct.get("is_primary")),
                        "active_time": active_ts,
                        "source": "chrome",
                        "aliases": [],
                    }
                )

        for email, ovr in sorted(overrides.items()):
            target_dir = ovr.get("profile_directory")
            matched = [
                c
                for c in candidates
                if c["email"] == email
                and (target_dir is None or c["profile_directory"] == target_dir)
            ]
            if matched:
                matched.sort(key=self._rankCandidate)
                best = matched[0]
                if target_dir is not None:
                    best["profile_directory"] = target_dir
                if ovr.get("profile_display_name") is not None:
                    best["profile_display_name"] = ovr["profile_display_name"]
                if ovr.get("authuser_slot") is not None:
                    best["authuser_slot"] = int(ovr["authuser_slot"])
                    best["takeout_url"] = self.takeoutUrl(best["authuser_slot"])
                best["aliases"] = list(ovr.get("aliases") or ())
                best["source"] = "chrome+override"
            elif target_dir is not None:
                known_prof = prof_by_dir.get(target_dir)
                disp = (
                    ovr.get("profile_display_name")
                    or (
                        str(known_prof["profile_display_name"])
                        if known_prof is not None
                        else target_dir
                    )
                )
                slot = (
                    int(ovr["authuser_slot"])
                    if ovr.get("authuser_slot") is not None
                    else 0
                )
                candidates.append(
                    {
                        "email": email,
                        "profile_directory": target_dir,
                        "profile_display_name": disp,
                        "authuser_slot": slot,
                        "takeout_url": self.takeoutUrl(slot),
                        "is_primary": slot == 0,
                        "active_time": 0.0,
                        "source": (
                            "chrome+override"
                            if known_prof is not None
                            else "override"
                        ),
                        "aliases": list(ovr.get("aliases") or ()),
                    }
                )
        return candidates

    def listAccounts(self, include_all: bool = False) -> List[Dict[str, Any]]:
        """List resolved Google accounts with Chrome profile and /u/{slot}/ URL."""
        candidates = self._mergeOverrides(self.discoverProfiles())
        if include_all:
            return sorted(
                candidates,
                key=lambda r: (
                    r["profile_directory"],
                    r["authuser_slot"],
                    r["email"],
                ),
            )
        best_by_email: Dict[str, Dict[str, Any]] = {}
        for row in sorted(candidates, key=self._rankCandidate):
            best_by_email.setdefault(row["email"], row)
        return sorted(
            best_by_email.values(),
            key=lambda r: (
                0 if r["profile_directory"] == "Default" else 1,
                r["profile_directory"],
                r["authuser_slot"],
                r["email"],
            ),
        )

    def resolveEmail(self, account: str) -> Dict[str, Any]:
        """Resolve an email address or configured alias to its Chrome /u/N slot."""
        needle = str(account or "").strip().lower()
        if not needle:
            raise ValueError("Account email or alias is required.")
        accounts = self.listAccounts(include_all=False)
        for row in accounts:
            if row["email"] == needle:
                return dict(row)
        for row in accounts:
            if needle in (row.get("aliases") or ()):
                return dict(row)
        known = ", ".join(r["email"] for r in accounts) or "none discovered"
        raise ValueError(
            f"Unknown Google account {account!r} (known: {known}). "
            f"Add an override in {self._config_path}."
        )

    @classmethod
    def formatTable(
        cls,
        rows: Sequence[Mapping[str, Any]],
        max_width: int = 80,
        title: str = "[CHROME GOOGLE TAKEOUT ACCOUNTS]",
    ) -> str:
        """Render <=80-column TextTable of Chrome profiles and /u/N slots."""
        formatted = [
            {
                "email": str(r.get("email") or ""),
                "profile_directory": str(r.get("profile_directory") or ""),
                "profile_display_name": str(
                    r.get("profile_display_name") or ""
                ),
                "slot": f"/u/{int(r.get('authuser_slot') or 0)}",
                "source": str(r.get("source") or ""),
            }
            for r in rows
        ]
        tbl = log.TextTable(
            [
                {"key": "email", "label": "EMAIL", "width": 25, "align": "left"},
                {"key": "profile_directory", "label": "PROFILE_DIR", "width": 13, "align": "left"},
                {"key": "profile_display_name", "label": "DISPLAY", "width": 14, "align": "left"},
                {"key": "slot", "label": "SLOT", "width": 5, "align": "left"},
                {"key": "source", "label": "SOURCE", "width": max(8, max_width - 69), "align": "left"},
            ],
            title=f"{title} ({len(formatted)} account(s))",
            max_width=max_width,
        )
        return tbl.render(formatted)
