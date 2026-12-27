#!/usr/bin/env python3
"""Unit tests for mxy.qs.Stream camelCase and legacy snake_case lifecycles."""

from pathlib import Path
import sys
import tempfile
import unittest
from typing import Any, Dict

_QS_ROOT = Path(__file__).resolve().parents[4]
_PROJECTS_ROOT = _QS_ROOT.parent
for _p in (_QS_ROOT / "lib" / "python", _PROJECTS_ROOT / "core" / "lib" / "python"):
    if _p.is_dir() and str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from mxy import qs  # noqa: E402


class _CamelStream(qs.Stream):
    """Concrete test stream implementing Option 1B camelCase stage methods."""

    STREAM_NAME = "camel_stream"

    def getRaw(self, **kwargs: Any) -> Dict[str, Any]:
        """Return synthetic Tier-1 raw summary."""
        return {"stage": "raw", "account": self.resolveAccount(kwargs.get("account"))}

    def splitRaw(self, **kwargs: Any) -> Dict[str, Any]:
        """Return synthetic Tier-2 split summary."""
        return {"stage": "split", "dir": str(self.interDir(kwargs.get("account")))}

    def cleanRaw(self, **kwargs: Any) -> Dict[str, Any]:
        """Return synthetic Tier-3 canonical summary."""
        return {"stage": "clean", "privacy": self.defaultTier}


class _LegacySnakeStream(qs.Stream):
    """Concrete test stream implementing legacy snake_case stage methods."""

    STREAM_NAME = "legacy_stream"

    def get_raw_data(self, **kwargs: Any) -> Dict[str, Any]:
        """Return synthetic legacy Tier-1 summary."""
        return {"stage": "legacy_raw", "account": self.resolve_account(kwargs.get("account"))}

    def split_raw_data(self, **kwargs: Any) -> Dict[str, Any]:
        """Return synthetic legacy Tier-2 summary."""
        return {"stage": "legacy_split", "dir": str(self.intermediary_dir(kwargs.get("account")))}

    def clean_raw_data(self, **kwargs: Any) -> Dict[str, Any]:
        """Return synthetic legacy Tier-3 summary."""
        return {"stage": "legacy_clean", "privacy": self.default_privacy_tier}


class _IncompleteStream(qs.Stream):
    """Incomplete stream missing required stage overrides."""

    STREAM_NAME = "broken"

class _HostTestStream(qs.Stream):
    """Concrete host-scoped test stream verifying SCOPE_HOST resolution."""

    STREAM_NAME = "host_stream"
    SCOPE_KIND = qs.Stream.SCOPE_HOST

    def getRaw(self, **kwargs: Any) -> Dict[str, Any]:
        """Return synthetic host Tier-1 summary."""
        return {"stage": "raw", "host": self.resolveScope(kwargs.get("scope"))}

    def splitRaw(self, **kwargs: Any) -> Dict[str, Any]:
        """Return synthetic host Tier-2 summary."""
        return {"stage": "split", "dir": str(self.streamDir(kwargs.get("scope")))}

    def cleanRaw(self, **kwargs: Any) -> Dict[str, Any]:
        """Return synthetic host Tier-3 summary."""
        return {"stage": "clean"}


class TestStream(unittest.TestCase):
    """Verify Stream camelCase contract, privacy validation, and snake_case parity."""

    @staticmethod
    def _makePaths(tmp: str) -> Any:
        """Create isolated qs.Paths instance in a resolved temp directory."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={})

    def test_validateTier(self) -> None:
        """Verify validateTier normalization and resolveAccount validation."""
        self.assertEqual(qs.Stream.validateTier(" TRUSTED "), "trusted")
        self.assertEqual(qs.Stream.validate_privacy_tier("Family"), "family")
        with self.assertRaises(ValueError):
            qs.Stream.validateTier("invalid_tier")

        with tempfile.TemporaryDirectory() as td:
            paths = self._makePaths(td)
            empty_stream = _CamelStream(paths=paths)
            with self.assertRaises(ValueError):
                empty_stream.resolveAccount()
            self.assertEqual(empty_stream.resolveAccount("wade"), "wade")

    def test_interDir(self) -> None:
        """Verify streamName, interDir, streamDir, and streamCasDir paths."""
        with tempfile.TemporaryDirectory() as td:
            paths = self._makePaths(td)
            stream = _CamelStream(paths=paths, account="wade", defaultTier="public")
            self.assertEqual(stream.streamName(), "camel_stream")
            self.assertEqual(
                stream.interDir(),
                paths.dataDir() / "stream" / "camel_stream" / "wade",
            )
            self.assertEqual(stream.interDir(), stream.streamDir())
            self.assertEqual(
                stream.streamCasDir(),
                paths.dataDir() / "stream_cas" / "camel_stream",
            )

    def test_dayLedger(self) -> None:
        """Verify dayLedger binds DayLedgerAdapter to interDir()/days."""
        with tempfile.TemporaryDirectory() as td:
            paths = self._makePaths(td)
            stream = _CamelStream(paths=paths, account="wade")
            ledger = stream.dayLedger()
            self.assertEqual(ledger.days_dir, stream.interDir() / "days")
            ledger.writeDay(
                "2026-12-18",
                [{"event_id": "e_1", "event_kind": "cmd", "start_epoch_ms": 1000}],
                fmt="pbl.gz",
            )
            loaded = ledger.loadDay("2026-12-18", as_day_record=False)
            self.assertEqual(len(loaded), 1)
            self.assertEqual(loaded[0]["stream"], "camel_stream")

    def test_runPipeline(self) -> None:
        """Verify runPipeline executes camelCase stages and legacy aliases."""
        with tempfile.TemporaryDirectory() as td:
            paths = self._makePaths(td)
            stream = _CamelStream(
                paths=paths, account="operator@example.com", defaultTier="trusted"
            )
            res_base = stream.runPipeline(includeClean=False)
            self.assertEqual(res_base["stream"], "camel_stream")
            self.assertIn("raw", res_base)
            self.assertNotIn("canonical", res_base)

            res_full = stream.runPipeline(includeClean=True)
            self.assertEqual(res_full["canonical"]["privacy"], "trusted")
            self.assertEqual(stream.get_raw_data()["stage"], "raw")

    def test_flow_legacy_snake_compat(self) -> None:
        """Verify legacy snake_case subclasses and abstract stage enforcement."""
        with tempfile.TemporaryDirectory() as td:
            paths = self._makePaths(td)
            legacy = _LegacySnakeStream(
                paths=paths,
                account="operator@example.com",
                default_privacy_tier="private",
            )
            res_snake = legacy.run_pipeline(include_clean=True)
            self.assertEqual(res_snake["raw"]["stage"], "legacy_raw")
            self.assertEqual(res_snake["canonical"]["privacy"], "private")

            res_camel = legacy.runPipeline(includeClean=True)
            self.assertEqual(res_camel["intermediary"]["stage"], "legacy_split")

            with self.assertRaises(TypeError):
                _IncompleteStream(paths=paths)

    def test_resolveScope(self) -> None:
        """Verify SCOPE_ACCOUNT vs SCOPE_HOST resolveScope validation."""
        self.assertEqual(qs.Stream.SCOPE_KIND, qs.Stream.SCOPE_ACCOUNT)
        self.assertEqual(_HostTestStream.SCOPE_KIND, qs.Stream.SCOPE_HOST)
        with tempfile.TemporaryDirectory() as td:
            paths = self._makePaths(td)
            hs = _HostTestStream(paths=paths, scope="peridot")
            self.assertEqual(hs.resolveScope(), "peridot")
            self.assertEqual(hs.resolveScope("spark1"), "spark1")
            empty_hs = _HostTestStream(paths=paths)
            with self.assertRaises(ValueError):
                empty_hs.resolveScope()

    def test_streamDir(self) -> None:
        """Verify streamDir, rawHostDir, and scoped dayLedger path bindings."""
        with tempfile.TemporaryDirectory() as td:
            paths = self._makePaths(td)
            hs = _HostTestStream(paths=paths, scope="peridot")
            self.assertEqual(
                hs.streamDir(),
                paths.streamDir("host_stream", "peridot"),
            )
            self.assertEqual(hs.interDir("spark1"), paths.streamDir("host_stream", "spark1"))
            self.assertEqual(hs.rawHostDir(), paths.rawHostDir())
            self.assertEqual(hs.rawHostDir("peridot"), paths.rawHostDir("peridot"))
            self.assertEqual(
                hs.dayLedger(scope="spark1").days_dir,
                paths.streamDir("host_stream", "spark1") / "days",
            )


if __name__ == "__main__":
    unittest.main()
