"""Application settings, hardware-aware model profiles, and capability inference."""

import ipaddress
import os
from pathlib import Path
from urllib.parse import urlparse
from pydantic_settings import BaseSettings, SettingsConfigDict


NEXTGEN_DIR = Path(__file__).resolve().parent.parent
NANDU_DIR = NEXTGEN_DIR.parent
FRONTEND_DIR = NEXTGEN_DIR / "frontend"
ASSETS_DIR = (NEXTGEN_DIR / "assets") if (NEXTGEN_DIR / "assets").exists() else (NANDU_DIR / "assets")


class Settings(BaseSettings):
    app_host: str = "127.0.0.1"
    app_port: int = 8000
    deployment_profile: str = "local_offline"  # "local_offline" | "cloud_hosted"
    cors_allow_origins: str = "http://127.0.0.1:8000,http://localhost:8000,https://garrf.in,https://www.garrf.in"
    rate_limit_rpm: int = 120
    session_ttl_seconds: int = 3600
    backend_access_token: str = ""
    local_connector_token: str = ""
    ollama_base_url: str = "http://127.0.0.1:11434"
    llamacpp_base_url: str = "http://127.0.0.1:8080/v1"
    campus_base_url: str = ""
    campus_default_model: str = ""
    request_timeout_seconds: float = 60.0
    max_campus_concurrency: int = 4

    @property
    def cors_allow_origins_list(self) -> list[str]:
        return [o.strip().rstrip("/") for o in self.cors_allow_origins.split(",") if o.strip() and o.strip() != "*"]

    @property
    def is_cloud_hosted(self) -> bool:
        return (
            self.deployment_profile.strip().lower() == "cloud_hosted"
            or os.environ.get("RENDER", "").strip().lower() == "true"
        )

    model_config = SettingsConfigDict(
        env_file=str(NEXTGEN_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )


def validate_external_base_url(url: str, is_cloud: bool = False) -> tuple[bool, str]:
    """Validate custom provider base URL and block private/metadata targets in cloud-hosted mode."""
    try:
        parsed = urlparse((url or "").strip())
    except ValueError:
        return False, "Malformed API base URL."
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return False, "API base URL must use http:// or https:// with a valid hostname."
    if is_cloud:
        if parsed.scheme != "https":
            return False, "Hosted mode requires HTTPS for custom external AI endpoints."
        host = parsed.hostname.lower()
        if host in ("localhost", "localhost.localdomain", "metadata.google.internal"):
            return False, "Private or loopback hosts cannot be targeted from cloud deployment."
        try:
            ip = ipaddress.ip_address(host)
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
                return False, "Private, loopback, or link-local IP addresses are blocked in cloud deployment."
        except ValueError:
            pass
    return True, ""


settings = Settings()


MODEL_PROFILES = [
    {
        "id": "lightweight_cpu",
        "label": "Lightweight (1.5B–4B) — CPU / 8 GB RAM",
        "recommended_models": ["qwen2.5:1.5b", "qwen2.5:3b", "qwen2.5-coder:1.5b"],
        "min_ram_gb": 4,
        "supports_vision": False,
        "notes": "Fastest local offline profile for 8 GB laptops; text & basic explanations only.",
    },
    {
        "id": "balanced_local",
        "label": "Balanced (7B–9B) — 16 GB RAM / 6–8 GB VRAM",
        "recommended_models": ["qwen2.5:7b", "qwen2.5vl:7b"],
        "min_ram_gb": 16,
        "supports_vision": True,
        "notes": "Recommended for full lesson planning and multimodal diagram analysis (qwen2.5vl:7b).",
    },
    {
        "id": "advanced_workstation",
        "label": "Advanced (14B) — 24–32 GB RAM / 12+ GB VRAM",
        "recommended_models": ["qwen2.5:14b", "qwen2.5vl:7b"],
        "min_ram_gb": 24,
        "supports_vision": True,
        "notes": "High-accuracy STEM derivations and multi-slide structuring.",
    },
    {
        "id": "campus_gpu",
        "label": "Campus GPU (30B–32B+) — Institutional vLLM / Ollama",
        "recommended_models": ["qwen2.5:32b", "qwen2.5vl:32b", "qwen2.5:72b"],
        "min_ram_gb": 48,
        "supports_vision": True,
        "notes": "Multi-user institutional deployment over authorized campus LAN/HTTPS.",
    },
]


VISION_MODEL_HINTS = (
    "vl", "vision", "llava", "minicpm-v", "pixtral", "qwen3.5", "garrf-anna-9b",
    "gpt-4o", "gpt-4.1", "gemini-1.5", "gemini-2.", "gemini-3",
    "claude-3", "claude-sonnet-4", "claude-opus-4",
)
EMBED_MODEL_HINTS = ("embed", "bge", "nomic", "mxbai", "e5-", "text-embedding")


def infer_capabilities(model_name: str, provider: str) -> dict:
    """Infer truthful model capabilities from model identifier and provider."""
    lower = (model_name or "").lower()
    is_embed_only = any(h in lower for h in EMBED_MODEL_HINTS) and "vl" not in lower
    supports_vision = any(h in lower for h in VISION_MODEL_HINTS)
    # Approximate context window defaults
    context_window = 32768
    if provider == "gemini":
        context_window = 1048576
    elif provider == "anthropic":
        context_window = 200000
    elif provider in ("openai", "openrouter"):
        context_window = 128000
    elif "1.5b" in lower or "3b" in lower:
        context_window = 32768

    return {
        "text": not is_embed_only,
        "vision": supports_vision,
        "structured_json": not is_embed_only,
        "streaming": not is_embed_only,
        "embeddings": is_embed_only or provider in ("ollama", "openai", "gemini"),
        "context_window": context_window,
    }
