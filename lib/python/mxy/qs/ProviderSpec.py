"""Canonical multi-LLM provider validation, model slugs, filter, and URL helpers."""

import re
from typing import Dict, FrozenSet, Optional, Tuple
from urllib.parse import urlparse


class ProviderSpec:
    """Validates 1-token lowercase LLM provider slugs, model slugs, and URLs."""

    PROVIDER_GEMINI = "gemini"
    PROVIDER_CLAUDE = "claude"
    PROVIDER_CHATGPT = "chatgpt"
    PROVIDER_GROK = "grok"
    DEFAULT_PROVIDER = PROVIDER_GEMINI

    VALID_PROVIDERS: Tuple[str, ...] = (
        PROVIDER_GEMINI,
        PROVIDER_CLAUDE,
        PROVIDER_CHATGPT,
        PROVIDER_GROK,
    )
    FILTER_ALL = "all"
    VALID_FILTERS: Tuple[str, ...] = (FILTER_ALL, *VALID_PROVIDERS)

    MODEL_GEMINI_4_CARBON = "gemini-4-carbon"
    MODEL_GEMINI_4_NEON = "gemini-4-neon"
    MODEL_GEMINI_4_ARGON = "gemini-4-argon"
    MODEL_GEMINI_4_HYDROGEN = "gemini-4-hydrogen"
    MODEL_GEMINI_4_HYDROGEN_THINKING = "gemini-4-hydrogen-thinking"
    MODEL_LLAMA_4_SCOUT_109B = "llama-4-scout-109b"
    MODEL_QWEN_CODER_32B = "qwen-coder-32b"
    MODEL_GEMMA_3_27B = "gemma-3-27b"
    MODEL_UNVERIFIED = "gemini-unverified"

    CANONICAL_MODELS: Tuple[str, ...] = (
        MODEL_GEMINI_4_CARBON,
        MODEL_GEMINI_4_NEON,
        MODEL_GEMINI_4_ARGON,
        MODEL_GEMINI_4_HYDROGEN,
        MODEL_GEMINI_4_HYDROGEN_THINKING,
        MODEL_LLAMA_4_SCOUT_109B,
        MODEL_QWEN_CODER_32B,
        MODEL_GEMMA_3_27B,
        MODEL_UNVERIFIED,
    )
    LOCAL_FARM_MODELS: FrozenSet[str] = frozenset({
        MODEL_LLAMA_4_SCOUT_109B,
        MODEL_QWEN_CODER_32B,
        MODEL_GEMMA_3_27B,
    })
    MODEL_ALIASES: Dict[str, str] = {
        "gemini-4-carbon": MODEL_GEMINI_4_CARBON,
        "gemini 4 carbon": MODEL_GEMINI_4_CARBON,
        "gemini-4-pro": MODEL_GEMINI_4_CARBON,
        "gemini 4 pro": MODEL_GEMINI_4_CARBON,
        "carbon": MODEL_GEMINI_4_CARBON,
        "gemini-4-neon": MODEL_GEMINI_4_NEON,
        "gemini 4 neon": MODEL_GEMINI_4_NEON,
        "neon": MODEL_GEMINI_4_NEON,
        "gemini-4-argon": MODEL_GEMINI_4_ARGON,
        "gemini 4 argon": MODEL_GEMINI_4_ARGON,
        "gemini-4-flash": MODEL_GEMINI_4_ARGON,
        "gemini 4 flash": MODEL_GEMINI_4_ARGON,
        "argon": MODEL_GEMINI_4_ARGON,
        "gemini-4-hydrogen-thinking": MODEL_GEMINI_4_HYDROGEN_THINKING,
        "gemini 4 hydrogen thinking": MODEL_GEMINI_4_HYDROGEN_THINKING,
        "hydrogen-thinking": MODEL_GEMINI_4_HYDROGEN_THINKING,
        "hydrogen thinking": MODEL_GEMINI_4_HYDROGEN_THINKING,
        "gemini-4-hydrogen": MODEL_GEMINI_4_HYDROGEN,
        "gemini 4 hydrogen": MODEL_GEMINI_4_HYDROGEN,
        "gemini-4-flash-lite": MODEL_GEMINI_4_HYDROGEN,
        "gemini 4 flash-lite": MODEL_GEMINI_4_HYDROGEN,
        "gemini 4 flash lite": MODEL_GEMINI_4_HYDROGEN,
        "hydrogen": MODEL_GEMINI_4_HYDROGEN,
        "llama-4-scout-109b": MODEL_LLAMA_4_SCOUT_109B,
        "llama 4 scout 109b": MODEL_LLAMA_4_SCOUT_109B,
        "llama-4-scout": MODEL_LLAMA_4_SCOUT_109B,
        "llama 4 scout": MODEL_LLAMA_4_SCOUT_109B,
        "qwen-coder-32b": MODEL_QWEN_CODER_32B,
        "qwen coder 32b": MODEL_QWEN_CODER_32B,
        "qwen-2.5-coder-32b": MODEL_QWEN_CODER_32B,
        "qwen2.5-coder-32b": MODEL_QWEN_CODER_32B,
        "gemma-3-27b": MODEL_GEMMA_3_27B,
        "gemma 3 27b": MODEL_GEMMA_3_27B,
        "gemma-3-27b-it": MODEL_GEMMA_3_27B,
        "gemini-unverified": MODEL_UNVERIFIED,
        "gemini ui unverified": MODEL_UNVERIFIED,
        "gemini ui": MODEL_UNVERIFIED,
        "unverified": MODEL_UNVERIFIED,
    }
    MODEL_HEADER_RE = re.compile(r"\bModel:\s*([^\|\n\r]+)", re.IGNORECASE)

    URL_TEMPLATES: Dict[str, str] = {
        PROVIDER_GEMINI: "https://gemini.google.com/app/{chat_id}",
        PROVIDER_CLAUDE: "https://claude.ai/chat/{chat_id}",
        PROVIDER_CHATGPT: "https://chatgpt.com/c/{chat_id}",
        PROVIDER_GROK: "https://grok.com/chat/{chat_id}",
    }
    SHORT_CODES: Dict[str, str] = {
        PROVIDER_GEMINI: "GEM",
        PROVIDER_CLAUDE: "CLD",
        PROVIDER_CHATGPT: "GPT",
        PROVIDER_GROK: "GRK",
    }
    TOKEN_RE = re.compile(r"^[a-z0-9]+$")

    @classmethod
    def normalize(cls, raw_provider: Optional[str]) -> str:
        """Normalize an optional provider string to a lowercase token."""
        if raw_provider is None:
            return cls.DEFAULT_PROVIDER
        cleaned = str(raw_provider).strip().lower()
        if not cleaned:
            return cls.DEFAULT_PROVIDER
        if cleaned in cls.VALID_PROVIDERS and cls.TOKEN_RE.match(cleaned):
            return cleaned
        raise ValueError(
            f"Invalid provider {raw_provider!r}; "
            f"expected one of {cls.VALID_PROVIDERS}."
        )

    @classmethod
    def normFilter(cls, raw_filter: Optional[str]) -> str:
        """Normalize an optional CLI filter to 'all' or a valid provider."""
        if raw_filter is None:
            return cls.FILTER_ALL
        cleaned = str(raw_filter).strip().lower()
        if not cleaned or cleaned == cls.FILTER_ALL:
            return cls.FILTER_ALL
        if cleaned in cls.VALID_PROVIDERS:
            return cleaned
        raise ValueError(
            f"Invalid provider filter {raw_filter!r}; "
            f"expected one of {cls.VALID_FILTERS}."
        )

    @classmethod
    def normModelSlug(cls, raw_model: Optional[str]) -> str:
        """Normalize a raw model label or ID into a canonical model_slug."""
        if raw_model is None:
            return cls.MODEL_UNVERIFIED
        cleaned = re.sub(r"[()\[\]]+", " ", str(raw_model).strip().lower())
        collapsed = " ".join(cleaned.replace("_", "-").split())
        if not collapsed:
            return cls.MODEL_UNVERIFIED
        hyphenated = collapsed.replace(" ", "-")
        for candidate in (collapsed, hyphenated):
            if candidate in cls.MODEL_ALIASES:
                return cls.MODEL_ALIASES[candidate]
        for slug in cls.CANONICAL_MODELS:
            if slug != cls.MODEL_UNVERIFIED and slug in hyphenated:
                return slug
        return cls.MODEL_UNVERIFIED

    @classmethod
    def isLocalFarmModel(cls, raw_model: Optional[str]) -> bool:
        """Return True when raw_model maps to an open-weight local farm model."""
        return cls.normModelSlug(raw_model) in cls.LOCAL_FARM_MODELS

    @classmethod
    def inferModelFromText(cls, raw_text: Optional[str]) -> str:
        """Extract and normalize a canonical model_slug from header or footer text."""
        text = str(raw_text or "")
        if not text:
            return cls.MODEL_UNVERIFIED
        matches = list(cls.MODEL_HEADER_RE.finditer(text))
        if matches:
            return cls.normModelSlug(matches[-1].group(1))
        lowered = text.lower().replace("_", "-")
        for slug in cls.CANONICAL_MODELS:
            if slug != cls.MODEL_UNVERIFIED and slug in lowered:
                return slug
        return cls.MODEL_UNVERIFIED

    @classmethod
    def inferFromUrl(cls, raw_url: Optional[str]) -> Optional[str]:
        """Infer a canonical provider slug from a conversation URL."""
        text = str(raw_url or "").strip()
        if not text:
            return None
        parsed = urlparse(text)
        host = (parsed.hostname or "").lower()
        path = (parsed.path or "").lower()
        if host == "gemini.google.com" or host.endswith(".gemini.google.com"):
            return cls.PROVIDER_GEMINI
        if host == "claude.ai" or host.endswith(".claude.ai"):
            return cls.PROVIDER_CLAUDE
        if host in ("chatgpt.com", "chat.openai.com") or host.endswith(
            ".chatgpt.com"
        ):
            return cls.PROVIDER_CHATGPT
        if host == "grok.com" or host.endswith(".grok.com"):
            return cls.PROVIDER_GROK
        if host in ("x.com", "twitter.com") and "/grok" in path:
            return cls.PROVIDER_GROK
        return None

    @classmethod
    def defaultChatUrl(
        cls, chat_id: str, provider: Optional[str] = None
    ) -> str:
        """Build the canonical default web URL for chat_id and provider."""
        clean_id = str(chat_id or "").strip()
        if not clean_id:
            raise ValueError("defaultChatUrl requires a non-empty chat_id.")
        prov = cls.normalize(provider)
        template = cls.URL_TEMPLATES[prov]
        return template.format(chat_id=clean_id)

    @classmethod
    def shortCode(cls, provider: Optional[str]) -> str:
        """Return a 3-letter uppercase label for compact <=80-column reports."""
        prov = cls.normalize(provider)
        return cls.SHORT_CODES[prov]

    # Legacy snake_case compatibility aliases.
    normalize_filter = normFilter
    norm_model_slug = normModelSlug
    is_local_farm_model = isLocalFarmModel
    infer_model_from_text = inferModelFromText
    infer_from_url = inferFromUrl
    default_chat_url = defaultChatUrl
    short_code = shortCode
