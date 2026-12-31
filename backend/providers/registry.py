"""Provider factory exposing strictly two user-facing modes: GARRF-Anna AI and Online API."""

from urllib.parse import urlparse

from ..config import settings
from ..schemas.ai import ProviderConnectionConfig
from .base import AIProvider, ProviderError
from .cloud_providers import AnthropicProvider, GeminiProvider
from .compatible_provider import OpenAICompatibleProvider
from .huggingface_provider import HuggingFaceProvider


MODE_PROVIDERS = {
    "garrf_anna_ai": {"huggingface_qwen35_9b", "institutional_server"},
    "online_api": {"gemini", "openai", "anthropic", "openrouter", "custom_openai"},
}


def _validate_url_scheme(url: str) -> None:
    if not url:
        return
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ProviderError(
            f"Invalid server URL '{url}'. Must start with http:// or https://.",
            status_code=400,
            code="invalid_url",
        )


def create_provider(config: ProviderConnectionConfig) -> AIProvider:
    """Validate execution mode rules and return the matching provider adapter."""
    allowed = MODE_PROVIDERS.get(config.mode, set())
    if config.provider not in allowed:
        raise ProviderError(
            f"Provider '{config.provider}' is not permitted under mode '{config.mode}'. "
            "Never silently switch between GARRF-Anna AI and Online API.",
            status_code=400,
            code="mode_provider_mismatch",
        )

    if config.mode == "garrf_anna_ai":
        if config.provider == "institutional_server":
            target_url = (config.base_url or settings.campus_base_url).strip()
            if not target_url:
                raise ProviderError(
                    "Institutional server URL is not configured on this deployment.",
                    status_code=503,
                    code="institutional_server_not_configured",
                )
            _validate_url_scheme(target_url)
            cfg_copy = config.model_copy(
                update={
                    "base_url": target_url,
                    "model": config.model or settings.campus_default_model or "Qwen/Qwen3.5-9B",
                }
            )
            return OpenAICompatibleProvider(cfg_copy)
        return HuggingFaceProvider(config)

    # Mode 2: Online API
    _validate_url_scheme(config.base_url)
    if not config.explicit_online_consent:
        raise ProviderError(
            "Explicit user consent is required before connecting or sending document content to an external Online API.",
            status_code=403,
            code="online_consent_required",
        )
    if not config.api_key or not config.api_key.get_secret_value().strip():
        raise ProviderError(
            f"An API key is required for online provider '{config.provider}'.",
            status_code=401,
            code="missing_api_key",
        )

    if config.provider == "gemini":
        return GeminiProvider(config)
    if config.provider == "anthropic":
        return AnthropicProvider(config)
    return OpenAICompatibleProvider(config)
