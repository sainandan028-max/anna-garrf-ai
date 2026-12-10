"""Dedicated Mode C cloud providers (Google Gemini & Anthropic Claude)."""

import json
import time
from typing import Any, AsyncIterator
import httpx

from ..schemas.ai import (
    ChatMessage,
    ModelInfo,
    ProviderConnectionConfig,
    ProviderTestResponse,
)
from .base import AIProvider, ProviderError, map_http_error


class GeminiProvider(AIProvider):
    """Google Gemini API provider using x-goog-api-key header (never query-string keys in logs)."""

    BASE_URL = "https://generativelanguage.googleapis.com/v1beta"

    def _headers(self) -> dict[str, str]:
        key = self.config.api_key.get_secret_value().strip() if self.config.api_key else ""
        if not key:
            raise ProviderError("Gemini API key is required.", status_code=401, code="missing_key")
        return {"Content-Type": "application/json", "x-goog-api-key": key}

    async def list_models(self) -> list[ModelInfo]:
        url = f"{self.BASE_URL}/models"
        try:
            async with httpx.AsyncClient(timeout=min(self.config.timeout_seconds, 12.0)) as client:
                resp = await client.get(url, headers=self._headers())
        except httpx.HTTPError as exc:
            raise ProviderError(f"Gemini network failure: {exc}", status_code=503) from exc
        if resp.status_code >= 400:
            raise map_http_error(resp.status_code, resp.text, "Google Gemini")

        models: list[ModelInfo] = []
        for m in resp.json().get("models", []):
            name = (m.get("name") or "").replace("models/", "")
            if not name or "gemini" not in name.lower():
                continue
            models.append(ModelInfo(id=name, name=name, capabilities=self.get_capabilities(name)))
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
            endpoint=self.BASE_URL,
            message=f"Connected to Google Gemini ({len(models)} Gemini model(s) available).",
            models=models[:30],
            selected_model_capabilities=caps,
            latency_ms=latency,
        )

    async def generate_text(
        self, messages: list[ChatMessage], request_id: str | None = None
    ) -> tuple[str, dict[str, Any]]:
        model = self.config.model or "gemini-2.5-flash"
        self._require_vision_if_images_present(messages)

        system_parts = [m.content for m in messages if m.role == "system"]
        contents = []
        for m in messages:
            if m.role == "system":
                continue
            parts: list[dict[str, Any]] = [{"text": m.content}]
            if m.image_base64:
                parts.append(
                    {"inline_data": {"mime_type": m.image_mime_type or "image/png", "data": m.image_base64}}
                )
            contents.append({"role": "model" if m.role == "assistant" else "user", "parts": parts})

        payload: dict[str, Any] = {
            "contents": contents,
            "generationConfig": {
                "temperature": self.config.temperature,
                "maxOutputTokens": self.config.max_tokens,
            },
        }
        if system_parts:
            payload["systemInstruction"] = {"parts": [{"text": "\n\n".join(system_parts)}]}

        url = f"{self.BASE_URL}/models/{model}:generateContent"
        try:
            async with httpx.AsyncClient(timeout=self.config.timeout_seconds) as client:
                resp = await client.post(url, headers=self._headers(), json=payload)
        except httpx.TimeoutException as exc:
            raise ProviderError("Gemini request timed out.", status_code=504, code="timeout") from exc
        except httpx.HTTPError as exc:
            raise ProviderError(f"Gemini HTTP error: {exc}", status_code=502) from exc

        if resp.status_code >= 400:
            raise map_http_error(resp.status_code, resp.text, "Google Gemini")

        data = resp.json()
        candidates = data.get("candidates") or []
        if not candidates:
            raise ProviderError("Gemini returned no candidates.", status_code=502, code="malformed_response")
        parts = (candidates[0].get("content") or {}).get("parts") or []
        text = "".join(p.get("text", "") for p in parts)
        return text, data.get("usageMetadata") or {}

    async def generate_embedding(self, texts: list[str]) -> list[list[float]]:
        model = self.config.model or "text-embedding-004"
        out: list[list[float]] = []
        url = f"{self.BASE_URL}/models/{model}:embedContent"
        async with httpx.AsyncClient(timeout=self.config.timeout_seconds) as client:
            for t in texts:
                resp = await client.post(
                    url,
                    headers=self._headers(),
                    json={"content": {"parts": [{"text": t}]}},
                )
                if resp.status_code >= 400:
                    raise map_http_error(resp.status_code, resp.text, "Google Gemini")
                out.append((resp.json().get("embedding") or {}).get("values", []))
        return out

    async def stream_response(
        self, messages: list[ChatMessage], request_id: str | None = None
    ) -> AsyncIterator[str]:
        text, _ = await self.generate_text(messages, request_id=request_id)
        yield text


class AnthropicProvider(AIProvider):
    """Anthropic Claude Messages API provider."""

    BASE_URL = "https://api.anthropic.com/v1"
    KNOWN_MODELS = ["claude-sonnet-4-20250514", "claude-3-7-sonnet-20250219", "claude-3-5-haiku-20241022"]

    def _headers(self) -> dict[str, str]:
        key = self.config.api_key.get_secret_value().strip() if self.config.api_key else ""
        if not key:
            raise ProviderError("Anthropic API key is required.", status_code=401, code="missing_key")
        return {
            "Content-Type": "application/json",
            "x-api-key": key,
            "anthropic-version": "2023-06-01",
        }

    async def list_models(self) -> list[ModelInfo]:
        url = f"{self.BASE_URL}/models"
        try:
            async with httpx.AsyncClient(timeout=min(self.config.timeout_seconds, 12.0)) as client:
                resp = await client.get(url, headers=self._headers())
        except httpx.HTTPError as exc:
            raise ProviderError(f"Anthropic network error: {exc}", status_code=503) from exc
        if resp.status_code >= 400:
            raise map_http_error(resp.status_code, resp.text, "Anthropic")
        items = resp.json().get("data") or []
        if not items:
            return [ModelInfo(id=m, name=m, capabilities=self.get_capabilities(m)) for m in self.KNOWN_MODELS]
        return [ModelInfo(id=m["id"], name=m["id"], capabilities=self.get_capabilities(m["id"])) for m in items if m.get("id")]

    async def check_connection(self) -> ProviderTestResponse:
        t0 = time.perf_counter()
        models = await self.list_models()
        latency = round((time.perf_counter() - t0) * 1000, 1)
        caps = self.get_capabilities(self.config.model) if self.config.model else None
        return ProviderTestResponse(
            ok=True,
            mode=self.config.mode,
            provider=self.config.provider,
            endpoint=self.BASE_URL,
            message=f"Connected to Anthropic ({len(models)} model(s) discovered).",
            models=models[:20],
            selected_model_capabilities=caps,
            latency_ms=latency,
        )

    async def generate_text(
        self, messages: list[ChatMessage], request_id: str | None = None
    ) -> tuple[str, dict[str, Any]]:
        model = self.config.model or self.KNOWN_MODELS[0]
        self._require_vision_if_images_present(messages)

        system_prompt = "\n\n".join(m.content for m in messages if m.role == "system")
        formatted: list[dict[str, Any]] = []
        for m in messages:
            if m.role == "system":
                continue
            if m.image_base64:
                formatted.append(
                    {
                        "role": m.role,
                        "content": [
                            {
                                "type": "image",
                                "source": {
                                    "type": "base64",
                                    "media_type": m.image_mime_type or "image/png",
                                    "data": m.image_base64,
                                },
                            },
                            {"type": "text", "text": m.content},
                        ],
                    }
                )
            else:
                formatted.append({"role": m.role, "content": m.content})

        payload: dict[str, Any] = {
            "model": model,
            "max_tokens": self.config.max_tokens,
            "temperature": self.config.temperature,
            "messages": formatted,
        }
        if system_prompt:
            payload["system"] = system_prompt

        try:
            async with httpx.AsyncClient(timeout=self.config.timeout_seconds) as client:
                resp = await client.post(f"{self.BASE_URL}/messages", headers=self._headers(), json=payload)
        except httpx.TimeoutException as exc:
            raise ProviderError("Anthropic request timed out.", status_code=504, code="timeout") from exc
        except httpx.HTTPError as exc:
            raise ProviderError(f"Anthropic HTTP error: {exc}", status_code=502) from exc

        if resp.status_code >= 400:
            raise map_http_error(resp.status_code, resp.text, "Anthropic")
        data = resp.json()
        blocks = data.get("content") or []
        text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
        return text, data.get("usage") or {}

    async def generate_embedding(self, texts: list[str]) -> list[list[float]]:
        raise ProviderError("Anthropic does not provide an embeddings endpoint.", status_code=400, code="unsupported")

    async def stream_response(
        self, messages: list[ChatMessage], request_id: str | None = None
    ) -> AsyncIterator[str]:
        text, _ = await self.generate_text(messages, request_id=request_id)
        yield text
