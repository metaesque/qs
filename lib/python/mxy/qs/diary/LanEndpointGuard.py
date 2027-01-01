"""Fail-closed LAN and Tailscale endpoint and model guard for local diary."""

import ipaddress
import os
from typing import Any, Dict, Mapping, Optional, Tuple
from urllib.parse import urlparse


class LanEndpointGuard:
    """Blocks non-LAN/cloud endpoints and cloud model routes unless overridden."""

    DEFAULT_HOST = "127.0.0.1"
    DEFAULT_PORT = 4000
    ENV_DIARY_API_BASE = "QS_DIARY_API_BASE"
    ENV_LITELLM_BASE = "LITELLM_API_BASE"
    ENV_MESH_BIND_IP = "MESH_BIND_IP"
    ENV_LITELLM_PORT = "LITELLM_PORT"

    ALLOWED_NETS: Tuple[Any, ...] = (
        ipaddress.ip_network("127.0.0.0/8"),
        ipaddress.ip_network("10.0.0.0/8"),
        ipaddress.ip_network("172.16.0.0/12"),
        ipaddress.ip_network("192.168.0.0/16"),
        ipaddress.ip_network("100.64.0.0/10"),
        ipaddress.ip_network("::1/128"),
        ipaddress.ip_network("fc00::/7"),
        ipaddress.ip_network("fe80::/10"),
    )
    LOCAL_EXACT_HOSTS = frozenset({"localhost", "localhost.localdomain"})
    LOCAL_SUFFIXES: Tuple[str, ...] = (".ts.net", ".local", ".lan", ".internal")
    CLOUD_MODEL_PREFIXES: Tuple[str, ...] = (
        "gemini/",
        "gemini-",
        "vertex_ai/",
        "openai/",
        "gpt-",
        "o1-",
        "o3-",
        "o4-",
        "anthropic/",
        "claude-",
        "xai/",
        "grok-",
        "bedrock/",
        "azure/",
        "cohere/",
        "mistral/",
        "perplexity/",
        "groq/",
        "together_ai/",
        "openrouter/",
    )

    @classmethod
    def isLocalHost(cls, host: str) -> bool:
        """Return True only when host is loopback, RFC1918 LAN, or Tailscale."""
        raw = str(host or "").strip().lower().rstrip(".")
        if not raw:
            return False
        if raw.startswith("[") and raw.endswith("]"):
            raw = raw[1:-1]
        if raw in cls.LOCAL_EXACT_HOSTS:
            return True
        if any(raw.endswith(sfx) and len(raw) > len(sfx) for sfx in cls.LOCAL_SUFFIXES):
            return True
        try:
            addr = ipaddress.ip_address(raw)
        except ValueError:
            return False
        return any(addr in net for net in cls.ALLOWED_NETS)

    @classmethod
    def isCloudModel(cls, model: str) -> bool:
        """Return True when model slug targets a cloud provider or hosted family."""
        clean = str(model or "").strip().lower()
        if not clean:
            return False
        return any(clean.startswith(pfx) for pfx in cls.CLOUD_MODEL_PREFIXES)

    @classmethod
    def validateEndpoint(
        cls, url: str, *, allow_cloud: bool = False
    ) -> Dict[str, Any]:
        """Validate endpoint URL scheme and fail closed on non-LAN hosts."""
        raw = str(url or "").strip()
        if not raw:
            raise ValueError("Diary endpoint URL must be non-empty.")
        parsed = urlparse(raw)
        scheme = str(parsed.scheme or "").lower()
        if scheme not in ("http", "https"):
            raise ValueError(
                f"Diary endpoint scheme must be http or https; got {raw!r}."
            )
        host = str(parsed.hostname or "").strip().lower()
        if not host:
            raise ValueError(f"Diary endpoint missing hostname: {raw!r}.")
        is_local = cls.isLocalHost(host)
        if not is_local and not allow_cloud:
            raise ValueError(
                f"Refused non-LAN diary endpoint {raw!r} (host={host!r}); "
                "use loopback, RFC1918 LAN, or Tailscale 100.64/10/.ts.net."
            )
        return {
            "ok": True,
            "url": raw.rstrip("/"),
            "host": host,
            "port": parsed.port,
            "is_local": is_local,
        }

    @classmethod
    def validateModel(
        cls, model: str, *, allow_cloud: bool = False
    ) -> Dict[str, Any]:
        """Validate model slug and fail closed on cloud-routed models."""
        clean = str(model or "").strip()
        if not clean:
            raise ValueError("Diary model name must be non-empty.")
        is_cloud = cls.isCloudModel(clean)
        if is_cloud and not allow_cloud:
            raise ValueError(
                f"Refused cloud model route {clean!r} in local-only diary mode."
            )
        return {
            "ok": True,
            "model": clean,
            "is_cloud": is_cloud,
        }

    @classmethod
    def validateRoute(
        cls, url: str, model: str, *, allow_cloud: bool = False
    ) -> Dict[str, Any]:
        """Validate both endpoint host and model slug atomically."""
        ep = cls.validateEndpoint(url, allow_cloud=allow_cloud)
        md = cls.validateModel(model, allow_cloud=allow_cloud)
        return {
            "ok": True,
            "url": ep["url"],
            "host": ep["host"],
            "port": ep["port"],
            "model": md["model"],
            "is_local": ep["is_local"],
            "is_cloud": md["is_cloud"],
        }

    @classmethod
    def resolveUrl(
        cls,
        explicit_url: Optional[str] = None,
        *,
        environ: Optional[Mapping[str, str]] = None,
        allow_cloud: bool = False,
    ) -> str:
        """Resolve local-farm OpenAI-compatible base URL and enforce LAN guard."""
        env = environ if environ is not None else os.environ
        cand = str(explicit_url or "").strip()
        if not cand:
            cand = str(env.get(cls.ENV_DIARY_API_BASE) or "").strip()
        if not cand:
            cand = str(env.get(cls.ENV_LITELLM_BASE) or "").strip()
        if not cand:
            host = str(env.get(cls.ENV_MESH_BIND_IP) or "").strip() or cls.DEFAULT_HOST
            raw_port = str(env.get(cls.ENV_LITELLM_PORT) or "").strip()
            port = int(raw_port) if raw_port.isdigit() else cls.DEFAULT_PORT
            cand = f"http://{host}:{port}/v1"
        return str(cls.validateEndpoint(cand, allow_cloud=allow_cloud)["url"])
