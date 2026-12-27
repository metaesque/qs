"""Abstract three-tier Quantified Self (QS) data stream lifecycle contract."""

import abc
from pathlib import Path
from typing import Any, Dict, Optional

from mxy import qs
from mxy.qs import proto  # DayLedgerAdapter


class Stream(abc.ABC):
    """Base interface standardizing Tier-1, Tier-2, and Tier-3 stream stages."""

    STREAM_NAME: str = "base"
    PRIVACY_TIERS = (
        "public",
        "community",
        "family",
        "trusted",
        "private",
        "nsfw",
        "opsec",
    )
    SCOPE_ACCOUNT: str = "account"
    SCOPE_HOST: str = "host"
    SCOPE_KINDS = (SCOPE_ACCOUNT, SCOPE_HOST)
    SCOPE_KIND: str = SCOPE_ACCOUNT

    def __init__(
        self,
        paths: Optional[Any] = None,
        account: str = "",
        default_privacy_tier: str = "private",
        *,
        defaultTier: Optional[str] = None,
        scope: str = "",
    ) -> None:
        """Bind Paths, optional default account/scope, and privacy tier."""
        self._verifyConcreteStages()
        if self.SCOPE_KIND not in self.SCOPE_KINDS:
            raise ValueError(
                f"Unknown SCOPE_KIND {self.SCOPE_KIND!r}; expected {self.SCOPE_KINDS}."
            )
        self.paths = paths if paths is not None else qs.Paths()
        self.account: str = str(account or "").strip()
        self.scope: str = str(scope or self.account or "").strip()
        raw_tier = defaultTier if defaultTier is not None else default_privacy_tier
        self.default_privacy_tier: str = self.validateTier(raw_tier)
        self.defaultTier: str = self.default_privacy_tier

    def _verifyConcreteStages(self) -> None:
        """Raise TypeError when neither camelCase nor legacy stage hooks exist."""
        cls = type(self)
        if cls is Stream:
            raise TypeError("Cannot instantiate abstract class Stream.")
        missing = []
        for camel_name, snake_name, base_camel, base_snake in (
            ("getRaw", "get_raw_data", Stream.getRaw, Stream._legacyGetRaw),
            ("splitRaw", "split_raw_data", Stream.splitRaw, Stream._legacySplitRaw),
            ("cleanRaw", "clean_raw_data", Stream.cleanRaw, Stream._legacyCleanRaw),
        ):
            has_camel = getattr(cls, camel_name, None) is not base_camel
            has_snake = getattr(cls, snake_name, None) is not base_snake
            if not (has_camel or has_snake):
                missing.append(camel_name)
        if missing:
            joined = ", ".join(missing)
            raise TypeError(
                f"Cannot instantiate abstract Stream {cls.__name__} missing: {joined}"
            )

    @classmethod
    def validateTier(cls, tier: str) -> str:
        """Normalize and validate a privacy tier label against PRIVACY_TIERS."""
        cleaned = str(tier or "").strip().lower()
        if cleaned not in cls.PRIVACY_TIERS:
            raise ValueError(
                f"Unknown privacy tier {tier!r}; expected one of {cls.PRIVACY_TIERS}."
            )
        return cleaned

    def streamName(self) -> str:
        """Return canonical lowercase stream slug."""
        slug = str(self.STREAM_NAME or "").strip().lower()
        if not slug:
            raise ValueError("Stream subclass must define a non-empty STREAM_NAME.")
        return self.paths.canonicalStream(slug)

    def resolveAccount(self, account: Optional[str] = None) -> str:
        """Resolve explicit account argument or bound default account."""
        eff = str(account if account is not None else self.account).strip()
        if not eff:
            raise ValueError(
                f"Stream '{self.streamName()}' requires a non-empty account."
            )
        return eff

    def resolveScope(self, scope: Optional[str] = None) -> str:
        """Resolve explicit scope or bound default account/host scope."""
        eff = str(scope if scope is not None else (self.scope or self.account)).strip()
        if not eff:
            raise ValueError(
                f"Stream '{self.streamName()}' requires a non-empty {self.SCOPE_KIND} scope."
            )
        return eff

    def streamDir(self, scope: Optional[str] = None) -> Path:
        """Return Tier-2 stream dir for this stream and optional scope."""
        eff_scope = (
            self.resolveScope(scope)
            if (scope is not None or self.scope or self.account)
            else None
        )
        return self.paths.streamDir(self.streamName(), eff_scope)

    def rawHostDir(self, host: Optional[str] = None) -> Path:
        """Return Tier-0 host raw dir (qs/data/raw/host[/{host}])."""
        return self.paths.rawHostDir(host)

    def interDir(self, account: Optional[str] = None) -> Path:
        """Return Tier-2 stream dir (legacy alias delegating to streamDir)."""
        return self.streamDir(account)

    def dayLedger(
        self, account: Optional[str] = None, *, scope: Optional[str] = None
    ) -> Any:
        """Return a Tier-2 DayLedgerAdapter bound to this stream's days/ dir."""
        raw_scope = scope if scope is not None else account
        eff_scope = (
            self.resolveScope(raw_scope)
            if (raw_scope is not None or self.scope or self.account)
            else ""
        )
        return proto.DayLedgerAdapter(
            self.streamDir(raw_scope) / "days",
            stream=self.streamName(),
            account=eff_scope,
        )

    def streamCasDir(self) -> Path:
        """Return Tier-1 record-CAS directory for this stream."""
        return self.paths.streamCasDir(self.streamName())

    def getRaw(self, **kwargs: Any) -> Dict[str, Any]:
        """Acquire or deduplicate Tier-1 close-to-original source artifacts."""
        if getattr(type(self), "get_raw_data", None) is not Stream._legacyGetRaw:
            return self.get_raw_data(**kwargs)
        raise NotImplementedError("Stream subclass must implement getRaw().")

    def splitRaw(self, **kwargs: Any) -> Dict[str, Any]:
        """Parse Tier-1 inputs into Tier-2 entity and per-day files."""
        if getattr(type(self), "split_raw_data", None) is not Stream._legacySplitRaw:
            return self.split_raw_data(**kwargs)
        raise NotImplementedError("Stream subclass must implement splitRaw().")

    def cleanRaw(self, **kwargs: Any) -> Dict[str, Any]:
        """Transform Tier-2 intermediary records into Tier-3 DB payloads."""
        if getattr(type(self), "clean_raw_data", None) is not Stream._legacyCleanRaw:
            return self.clean_raw_data(**kwargs)
        raise NotImplementedError("Stream subclass must implement cleanRaw().")

    def runPipeline(
        self, includeClean: bool = False, **kwargs: Any
    ) -> Dict[str, Any]:
        """Execute getRaw -> splitRaw (and optional cleanRaw)."""
        raw_summary = self.getRaw(**kwargs)
        split_summary = self.splitRaw(**kwargs)
        result: Dict[str, Any] = {
            "stream": self.streamName(),
            "raw": raw_summary,
            "intermediary": split_summary,
        }
        if includeClean:
            result["canonical"] = self.cleanRaw(**kwargs)
        return result

    def _legacyGetRaw(self, **kwargs: Any) -> Dict[str, Any]:
        """Forward legacy get_raw_data calls to getRaw."""
        return self.getRaw(**kwargs)

    def _legacySplitRaw(self, **kwargs: Any) -> Dict[str, Any]:
        """Forward legacy split_raw_data calls to splitRaw."""
        return self.splitRaw(**kwargs)

    def _legacyCleanRaw(self, **kwargs: Any) -> Dict[str, Any]:
        """Forward legacy clean_raw_data calls to cleanRaw."""
        return self.cleanRaw(**kwargs)

    def _legacyRunPipeline(
        self, include_clean: bool = False, **kwargs: Any
    ) -> Dict[str, Any]:
        """Forward legacy run_pipeline calls to runPipeline."""
        return self.runPipeline(includeClean=include_clean, **kwargs)


for _s_alias, _s_target in (
    ("validate_privacy_tier", "validateTier"),
    ("stream_name", "streamName"),
    ("resolve_account", "resolveAccount"),
    ("intermediary_dir", "interDir"),
    ("stream_cas_dir", "streamCasDir"),
    ("get_raw_data", "_legacyGetRaw"),
    ("split_raw_data", "_legacySplitRaw"),
    ("clean_raw_data", "_legacyCleanRaw"),
    ("run_pipeline", "_legacyRunPipeline"),
):
    setattr(Stream, _s_alias, getattr(Stream, _s_target))
