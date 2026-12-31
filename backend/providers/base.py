"""Abstract AI provider contract, normalized errors, and request cancellation registry."""

from abc import ABC, abstractmethod
import asyncio
import json
import re
from typing import Any, AsyncIterator

from ..config import infer_capabilities
from ..schemas.ai import (
    ChatMessage,
    ModelCapabilities,
    ModelInfo,
    ProviderConnectionConfig,
    ProviderTestResponse,
)


class ProviderError(Exception):
    """Normalized provider failure with HTTP status code and user-actionable detail."""

    def __init__(self, message: str, status_code: int = 502, code: str = "provider_error"):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code


class RequestCancellationRegistry:
    """Tracks active asyncio tasks/flags by request_id so users can cancel inference."""

    def __init__(self) -> None:
        self._tasks: dict[str, asyncio.Task[Any]] = {}
        self._cancelled: set[str] = set()

    def register(self, request_id: str, task: asyncio.Task[Any]) -> None:
        self._tasks[request_id] = task

    def unregister(self, request_id: str) -> None:
        self._tasks.pop(request_id, None)
        self._cancelled.discard(request_id)

    def cancel(self, request_id: str) -> bool:
        self._cancelled.add(request_id)
        task = self._tasks.get(request_id)
        if task and not task.done():
            task.cancel()
            return True
        return False

    def is_cancelled(self, request_id: str) -> bool:
        return request_id in self._cancelled


cancellation_registry = RequestCancellationRegistry()


def extract_json_object(raw_text: str) -> dict[str, Any]:
    """Parse JSON from model output, tolerating fenced markdown blocks."""
    cleaned = raw_text.strip()
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned, re.IGNORECASE)
    if fence:
        cleaned = fence.group(1).strip()
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise ProviderError(
            f"Model returned malformed JSON: {exc.msg}",
            status_code=422,
            code="malformed_json",
        ) from exc
    if not isinstance(parsed, dict):
        raise ProviderError(
            "Expected a JSON object from structured generation.",
            status_code=422,
            code="malformed_json",
        )
    return parsed


def map_http_error(status: int, body: str, provider_name: str) -> ProviderError:
    """Translate HTTP errors from inference backends into clear, safe messages."""
    snippet = body.strip()[:220]
    if status in (401, 403):
        return ProviderError(
            f"Authentication failed for {provider_name}. Verify your API key or token.",
            status_code=401,
            code="auth_failed",
        )
    if status == 402:
        return ProviderError(
            f"Insufficient credits or billing limit reached on {provider_name}.",
            status_code=402,
            code="insufficient_credits",
        )
    if status == 429:
        return ProviderError(
            f"Rate limit or quota exceeded on {provider_name}. Please retry shortly.",
            status_code=429,
            code="rate_limited",
        )
    if status == 404:
        return ProviderError(
            f"Requested model or endpoint was not found on {provider_name}. ({snippet})",
            status_code=404,
            code="model_not_found",
        )
    return ProviderError(
        f"{provider_name} returned HTTP {status}: {snippet}",
        status_code=502,
        code="upstream_http_error",
    )


class AIProvider(ABC):
    """Common provider contract consumed by all GARRF-Anna workflows."""

    def __init__(self, config: ProviderConnectionConfig) -> None:
        self.config = config

    def get_capabilities(self, model_name: str | None = None) -> ModelCapabilities:
        caps = infer_capabilities(model_name or self.config.model, self.config.provider)
        return ModelCapabilities(**caps)

    def _require_vision_if_images_present(self, messages: list[ChatMessage]) -> None:
        has_images = any(bool(m.image_base64) for m in messages)
        if not has_images:
            return
        caps = self.get_capabilities()
        if not caps.vision:
            raise ProviderError(
                f"Selected model '{self.config.model}' is text-only and cannot analyse images or diagrams. "
                "Switch to a vision-capable model (for example qwen2.5vl:7b, gemini-2.5-flash, or gpt-4o-mini).",
                status_code=400,
                code="vision_not_supported",
            )

    @abstractmethod
    async def check_connection(self) -> ProviderTestResponse:
        ...

    @abstractmethod
    async def list_models(self) -> list[ModelInfo]:
        ...

    @abstractmethod
    async def generate_text(
        self, messages: list[ChatMessage], request_id: str | None = None
    ) -> tuple[str, dict[str, Any]]:
        ...

    async def generate_structured_output(
        self,
        messages: list[ChatMessage],
        schema: dict[str, Any],
        request_id: str | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Generate validated JSON output using schema instructions and bounded parsing."""
        schema_prompt = ChatMessage(
            role="system",
            content=(
                "Respond ONLY with a valid JSON object matching this JSON Schema (no prose, no markdown):\n"
                + json.dumps(schema, ensure_ascii=True)
            ),
        )
        raw, usage = await self.generate_text([schema_prompt, *messages], request_id=request_id)
        return extract_json_object(raw), usage

    async def analyse_image(
        self,
        prompt: str,
        image_base64: str,
        mime_type: str = "image/png",
        request_id: str | None = None,
    ) -> tuple[str, dict[str, Any]]:
        msg = ChatMessage(
            role="user",
            content=prompt,
            image_base64=image_base64,
            image_mime_type=mime_type,
        )
        self._require_vision_if_images_present([msg])
        return await self.generate_text([msg], request_id=request_id)

    @abstractmethod
    async def generate_embedding(self, texts: list[str]) -> list[list[float]]:
        ...

    @abstractmethod
    async def stream_response(
        self, messages: list[ChatMessage], request_id: str | None = None
    ) -> AsyncIterator[str]:
        ...

    async def cancel_request(self, request_id: str) -> bool:
        return cancellation_registry.cancel(request_id)
