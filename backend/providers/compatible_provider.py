"""OpenAI-compatible provider adapter for llama.cpp, Campus vLLM/Ollama, OpenAI, OpenRouter, and custom endpoints."""

import asyncio
import json
import time
from typing import Any, AsyncIterator
import httpx

from ..config import settings, validate_external_base_url
from ..schemas.ai import (
    ChatMessage,
    ModelInfo,
    ProviderConnectionConfig,
    ProviderTestResponse,
)
from .base import AIProvider, ProviderError, map_http_error


_campus_semaphore = asyncio.Semaphore(settings.max_campus_concurrency)

DEFAULT_BASE_URLS = {
    "llamacpp": settings.llamacpp_base_url,
    "openai": "https://api.openai.com/v1",
    "openrouter": "https://openrouter.ai/api/v1",
}


class OpenAICompatibleProvider(AIProvider):
    """Unified adapter for any OpenAI `/v1/chat/completions` & `/v1/models` compatible runtime."""

    def _endpoint(self) -> str:
        base = (self.config.base_url or DEFAULT_BASE_URLS.get(self.config.provider, "")).strip().rstrip("/")
        if not base:
            raise ProviderError(
                f"Server base URL is required for provider '{self.config.provider}'.",
                status_code=400,
                code="missing_base_url",
            )
        ok, err_msg = validate_external_base_url(base, is_cloud=settings.is_cloud_hosted)
        if not ok:
            raise ProviderError(err_msg, status_code=400, code="unsafe_base_url")
        if not base.endswith("/v1") and self.config.provider == "campus_ollama":
            base = f"{base}/v1"
        return base

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.config.api_key:
            secret = self.config.api_key.get_secret_value().strip()
            if secret:
                headers["Authorization"] = f"Bearer {secret}"
        return headers

    async def list_models(self) -> list[ModelInfo]:
        url = f"{self._endpoint()}/models"
        try:
            async with httpx.AsyncClient(timeout=min(self.config.timeout_seconds, 12.0)) as client:
                resp = await client.get(url, headers=self._headers())
        except httpx.ConnectError as exc:
            raise ProviderError(
                f"Cannot reach server at {self._endpoint()}. Verify host, port, and network access.",
                status_code=503,
                code="server_unreachable",
            ) from exc
        except httpx.HTTPError as exc:
            raise ProviderError(f"Connection check failed: {exc}", status_code=502) from exc

        if resp.status_code >= 400:
            raise map_http_error(resp.status_code, resp.text, self.config.provider)

        data = resp.json()
        items = data.get("data") or data.get("models") or []
        models: list[ModelInfo] = []
        for item in items:
            mid = item.get("id") or item.get("name") or ""
            if not mid:
                continue
            models.append(
                ModelInfo(
                    id=mid,
                    name=mid,
                    capabilities=self.get_capabilities(mid),
                )
            )
        return models

    async def check_connection(self) -> ProviderTestResponse:
        t0 = time.perf_counter()
        models = await self.list_models()
        latency = round((time.perf_counter() - t0) * 1000, 1)
        caps = self.get_capabilities(self.config.model) if self.config.model else None
        return ProviderTestResponse(
            ok=True,
            mode=self.config.mode,
            provider=self.config.provider,
            endpoint=self._endpoint(),
            message=f"Connected to {self.config.provider} ({len(models)} model(s) listed).",
            models=models[:50],
            selected_model_capabilities=caps,
            latency_ms=latency,
        )

    def _format_messages(self, messages: list[ChatMessage]) -> list[dict[str, Any]]:
        formatted: list[dict[str, Any]] = []
        for m in messages:
            if m.image_base64:
                mime = m.image_mime_type or "image/png"
                formatted.append(
                    {
                        "role": m.role,
                        "content": [
                            {"type": "text", "text": m.content},
                            {
                                "type": "image_url",
                                "image_url": {"url": f"data:{mime};base64,{m.image_base64}"},
                            },
                        ],
                    }
                )
            else:
                formatted.append({"role": m.role, "content": m.content})
        return formatted

    async def _post_chat(self, payload: dict[str, Any]) -> dict[str, Any]:
        url = f"{self._endpoint()}/chat/completions"
        try:
            async with httpx.AsyncClient(timeout=self.config.timeout_seconds) as client:
                resp = await client.post(url, headers=self._headers(), json=payload)
        except httpx.ConnectError as exc:
            raise ProviderError(
                f"Network failure connecting to {self._endpoint()}.",
                status_code=503,
                code="network_error",
            ) from exc
        except httpx.TimeoutException as exc:
            raise ProviderError(
                f"Request timed out after {self.config.timeout_seconds}s.",
                status_code=504,
                code="timeout",
            ) from exc
        except httpx.HTTPError as exc:
            raise ProviderError(f"HTTP request error: {exc}", status_code=502) from exc

        if resp.status_code >= 400:
            raise map_http_error(resp.status_code, resp.text, self.config.provider)
        return resp.json()

    async def generate_text(
        self, messages: list[ChatMessage], request_id: str | None = None
    ) -> tuple[str, dict[str, Any]]:
        if not self.config.model:
            raise ProviderError("No model name specified.", status_code=400, code="missing_model")
        self._require_vision_if_images_present(messages)

        payload = {
            "model": self.config.model,
            "messages": self._format_messages(messages),
            "max_tokens": self.config.max_tokens,
            "temperature": self.config.temperature,
            "stream": False,
        }
        if self.config.mode == "campus_server":
            async with _campus_semaphore:
                data = await self._post_chat(payload)
        else:
            data = await self._post_chat(payload)

        choices = data.get("choices") or []
        if not choices:
            raise ProviderError("Provider returned empty choices.", status_code=502, code="malformed_response")
        text = (choices[0].get("message") or {}).get("content", "")
        return text, data.get("usage") or {}

    async def generate_embedding(self, texts: list[str]) -> list[list[float]]:
        if not self.config.model:
            raise ProviderError("No embedding model specified.", status_code=400, code="missing_model")
        url = f"{self._endpoint()}/embeddings"
        try:
            async with httpx.AsyncClient(timeout=self.config.timeout_seconds) as client:
                resp = await client.post(
                    url,
                    headers=self._headers(),
                    json={"model": self.config.model, "input": texts},
                )
        except httpx.HTTPError as exc:
            raise ProviderError(f"Embedding request failed: {exc}", status_code=502) from exc
        if resp.status_code >= 400:
            raise map_http_error(resp.status_code, resp.text, self.config.provider)
        return [item["embedding"] for item in resp.json().get("data", [])]

    async def stream_response(
        self, messages: list[ChatMessage], request_id: str | None = None
    ) -> AsyncIterator[str]:
        if not self.config.model:
            raise ProviderError("No model name specified.", status_code=400, code="missing_model")
        self._require_vision_if_images_present(messages)

        payload = {
            "model": self.config.model,
            "messages": self._format_messages(messages),
            "max_tokens": self.config.max_tokens,
            "temperature": self.config.temperature,
            "stream": True,
        }
        url = f"{self._endpoint()}/chat/completions"
        async with httpx.AsyncClient(timeout=self.config.timeout_seconds) as client:
            async with client.stream("POST", url, headers=self._headers(), json=payload) as resp:
                if resp.status_code >= 400:
                    body = (await resp.aread()).decode("utf-8", errors="replace")
                    raise map_http_error(resp.status_code, body, self.config.provider)
                async for line in resp.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    raw = line[5:].strip()
                    if raw == "[DONE]":
                        break
                    chunk = json.loads(raw)
                    delta = ((chunk.get("choices") or [{}])[0].get("delta") or {}).get("content")
                    if delta:
                        yield delta
