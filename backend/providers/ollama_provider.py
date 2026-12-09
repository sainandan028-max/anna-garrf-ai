"""Mode A: Local Offline Ollama inference provider."""

import json
import time
from typing import Any, AsyncIterator
import httpx

from ..config import settings
from ..schemas.ai import (
    ChatMessage,
    ModelCapabilities,
    ModelInfo,
    ProviderConnectionConfig,
    ProviderTestResponse,
)
from .base import AIProvider, ProviderError, map_http_error


class OllamaProvider(AIProvider):
    """Connects to a locally running Ollama server (default http://127.0.0.1:11434)."""

    def _endpoint(self) -> str:
        return (self.config.base_url or settings.ollama_base_url).rstrip("/")

    async def list_models(self) -> list[ModelInfo]:
        url = f"{self._endpoint()}/api/tags"
        try:
            async with httpx.AsyncClient(timeout=min(self.config.timeout_seconds, 10.0)) as client:
                resp = await client.get(url)
        except httpx.ConnectError as exc:
            raise ProviderError(
                f"Cannot reach local Ollama at {self._endpoint()}. Start Ollama ('ollama serve') and verify it is running.",
                status_code=503,
                code="ollama_unreachable",
            ) from exc
        except httpx.HTTPError as exc:
            raise ProviderError(f"Ollama connection error: {exc}", status_code=502) from exc

        if resp.status_code >= 400:
            raise map_http_error(resp.status_code, resp.text, "Ollama")

        data = resp.json()
        models: list[ModelInfo] = []
        for m in data.get("models", []):
            name = m.get("name") or m.get("model") or ""
            if not name:
                continue
            models.append(
                ModelInfo(
                    id=name,
                    name=name,
                    size_bytes=m.get("size"),
                    capabilities=self.get_capabilities(name),
                )
            )
        return models

    async def check_connection(self) -> ProviderTestResponse:
        t0 = time.perf_counter()
        models = await self.list_models()
        latency = round((time.perf_counter() - t0) * 1000, 1)
        selected_caps: ModelCapabilities | None = None
        if self.config.model:
            installed_names = {m.id for m in models}
            if self.config.model not in installed_names:
                return ProviderTestResponse(
                    ok=False,
                    mode=self.config.mode,
                    provider=self.config.provider,
                    endpoint=self._endpoint(),
                    message=(
                        f"Ollama is running, but model '{self.config.model}' is not installed. "
                        f"Run: ollama pull {self.config.model}"
                    ),
                    models=models,
                    selected_model_capabilities=self.get_capabilities(self.config.model),
                    latency_ms=latency,
                )
            selected_caps = self.get_capabilities(self.config.model)

        return ProviderTestResponse(
            ok=True,
            mode=self.config.mode,
            provider=self.config.provider,
            endpoint=self._endpoint(),
            message=f"Connected to local Ollama ({len(models)} installed model(s) discovered).",
            models=models,
            selected_model_capabilities=selected_caps,
            latency_ms=latency,
        )

    def _to_ollama_messages(self, messages: list[ChatMessage]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for m in messages:
            item: dict[str, Any] = {"role": m.role, "content": m.content}
            if m.image_base64:
                item["images"] = [m.image_base64]
            out.append(item)
        return out

    async def generate_text(
        self, messages: list[ChatMessage], request_id: str | None = None
    ) -> tuple[str, dict[str, Any]]:
        if not self.config.model:
            raise ProviderError("No Ollama model selected.", status_code=400, code="missing_model")
        self._require_vision_if_images_present(messages)

        payload = {
            "model": self.config.model,
            "messages": self._to_ollama_messages(messages),
            "stream": False,
            "options": {
                "temperature": self.config.temperature,
                "num_predict": self.config.max_tokens,
            },
        }
        url = f"{self._endpoint()}/api/chat"
        try:
            async with httpx.AsyncClient(timeout=self.config.timeout_seconds) as client:
                resp = await client.post(url, json=payload)
        except httpx.ConnectError as exc:
            raise ProviderError(
                f"Cannot connect to Ollama at {self._endpoint()}. Ensure Ollama is running.",
                status_code=503,
                code="ollama_unreachable",
            ) from exc
        except httpx.TimeoutException as exc:
            raise ProviderError(
                f"Ollama timed out after {self.config.timeout_seconds}s. Try a smaller quantized model or increase timeout.",
                status_code=504,
                code="timeout",
            ) from exc
        except httpx.HTTPError as exc:
            raise ProviderError(f"Ollama HTTP failure: {exc}", status_code=502) from exc

        if resp.status_code >= 400:
            raise map_http_error(resp.status_code, resp.text, "Ollama")

        data = resp.json()
        text = (data.get("message") or {}).get("content", "")
        usage = {
            "prompt_tokens": data.get("prompt_eval_count", 0),
            "completion_tokens": data.get("eval_count", 0),
        }
        return text, usage

    async def generate_embedding(self, texts: list[str]) -> list[list[float]]:
        if not self.config.model:
            raise ProviderError("Select an Ollama embedding model first.", status_code=400, code="missing_model")
        url = f"{self._endpoint()}/api/embed"
        try:
            async with httpx.AsyncClient(timeout=self.config.timeout_seconds) as client:
                resp = await client.post(url, json={"model": self.config.model, "input": texts})
        except httpx.HTTPError as exc:
            raise ProviderError(f"Ollama embedding request failed: {exc}", status_code=502) from exc
        if resp.status_code >= 400:
            raise map_http_error(resp.status_code, resp.text, "Ollama")
        return resp.json().get("embeddings", [])

    async def stream_response(
        self, messages: list[ChatMessage], request_id: str | None = None
    ) -> AsyncIterator[str]:
        if not self.config.model:
            raise ProviderError("No Ollama model selected.", status_code=400, code="missing_model")
        self._require_vision_if_images_present(messages)

        payload = {
            "model": self.config.model,
            "messages": self._to_ollama_messages(messages),
            "stream": True,
            "options": {
                "temperature": self.config.temperature,
                "num_predict": self.config.max_tokens,
            },
        }
        url = f"{self._endpoint()}/api/chat"
        async with httpx.AsyncClient(timeout=self.config.timeout_seconds) as client:
            async with client.stream("POST", url, json=payload) as resp:
                if resp.status_code >= 400:
                    body = (await resp.aread()).decode("utf-8", errors="replace")
                    raise map_http_error(resp.status_code, body, "Ollama")
                async for line in resp.aiter_lines():
                    if not line.strip():
                        continue
                    chunk = json.loads(line)
                    delta = (chunk.get("message") or {}).get("content", "")
                    if delta:
                        yield delta
