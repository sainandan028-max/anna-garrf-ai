"""Direct Hugging Face local provider for GARRF-Anna 9B (Qwen/Qwen3.5-9B)."""

import asyncio
import threading
import time
from typing import Any, AsyncIterator

from ..local_ai.inference_engine import generate_local_response
from ..local_ai.model_config import GARRF_ANNA_9B_PROFILE
from ..local_ai.model_manager import LocalModelNotReadyError, model_manager
from ..schemas.ai import (
    ChatMessage,
    ModelCapabilities,
    ModelInfo,
    ProviderConnectionConfig,
    ProviderTestResponse,
)
from .base import AIProvider, ProviderError


class HuggingFaceProvider(AIProvider):
    """Executes GARRF-Anna 9B locally via Hugging Face Transformers + PyTorch (offline)."""

    def __init__(self, config: ProviderConnectionConfig) -> None:
        super().__init__(config)
        self._cancel_events: dict[str, threading.Event] = {}

    def get_capabilities(self, model_name: str | None = None) -> ModelCapabilities:
        return ModelCapabilities(
            text=GARRF_ANNA_9B_PROFILE.supports_text,
            vision=GARRF_ANNA_9B_PROFILE.supports_vision,
            structured_json=GARRF_ANNA_9B_PROFILE.supports_structured_json,
            streaming=GARRF_ANNA_9B_PROFILE.supports_streaming,
            embeddings=False,
            context_window=GARRF_ANNA_9B_PROFILE.context_limit,
        )

    async def list_models(self) -> list[ModelInfo]:
        status = model_manager.status(self.config.base_url)
        label = (
            f"{GARRF_ANNA_9B_PROFILE.model_profile_name} ({GARRF_ANNA_9B_PROFILE.base_model_id})"
            if status["ready"]
            else f"{GARRF_ANNA_9B_PROFILE.model_profile_name} [Setup Required]"
        )
        return [
            ModelInfo(
                id="garrf-anna-9b",
                name=label,
                capabilities=self.get_capabilities(),
            )
        ]

    async def check_connection(self) -> ProviderTestResponse:
        t0 = time.perf_counter()
        status = model_manager.status(self.config.base_url)
        models = await self.list_models()
        latency = round((time.perf_counter() - t0) * 1000, 1)

        if status["ready"]:
            msg = (
                f"GARRF-Anna 9B ready on {status['device_label']} "
                f"(weights at {status['weights_dir']})."
            )
        else:
            msg = "GARRF-Anna 9B setup required: " + " ".join(status["issues"])

        return ProviderTestResponse(
            ok=status["ready"],
            mode=self.config.mode,
            provider=self.config.provider,
            endpoint=status["weights_dir"],
            message=msg,
            models=models,
            selected_model_capabilities=self.get_capabilities(),
            latency_ms=latency,
        )

    async def generate_text(
        self, messages: list[ChatMessage], request_id: str | None = None
    ) -> tuple[str, dict[str, Any]]:
        cancel_ev = threading.Event()
        if request_id:
            self._cancel_events[request_id] = cancel_ev
        try:
            return await asyncio.to_thread(
                generate_local_response,
                messages,
                self.config.max_tokens,
                self.config.temperature,
                self.config.base_url,
                cancel_ev,
            )
        except LocalModelNotReadyError as exc:
            raise ProviderError(str(exc), status_code=503, code="local_model_not_ready") from exc
        except Exception as exc:
            raise ProviderError(f"GARRF-Anna 9B inference failed: {exc}", status_code=500) from exc
        finally:
            if request_id:
                self._cancel_events.pop(request_id, None)

    async def generate_embedding(self, texts: list[str]) -> list[list[float]]:
        raise ProviderError(
            "Local embeddings are handled by the retrieval module rather than Qwen3.5-9B generation.",
            status_code=400,
            code="unsupported",
        )

    async def stream_response(
        self, messages: list[ChatMessage], request_id: str | None = None
    ) -> AsyncIterator[str]:
        text, _ = await self.generate_text(messages, request_id=request_id)
        yield text

    async def cancel_request(self, request_id: str) -> bool:
        ev = self._cancel_events.get(request_id)
        if ev:
            ev.set()
        return await super().cancel_request(request_id)
