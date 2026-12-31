"""Direct Hugging Face local provider supporting hardware-adaptive Anna GARRF AI profiles."""

import asyncio
import threading
import time
from typing import Any, AsyncIterator

from ..local_ai.inference_engine import generate_local_response
from ..local_ai.model_config import get_model_profile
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
    """Executes the selected or recommended Anna GARRF Qwen3.5 profile locally offline."""

    def __init__(self, config: ProviderConnectionConfig) -> None:
        super().__init__(config)
        self._cancel_events: dict[str, threading.Event] = {}

    def _effective_profile_id(self) -> str:
        req_pid = (self.config.profile_id or "auto").strip()
        if req_pid == "auto":
            status = model_manager.status(
                weights_path=self.config.base_url,
                profile_id="auto",
                preference=self.config.optimization_preference,
            )
            return status.get("recommended_profile_id") or "garrf-anna-9b"
        return get_model_profile(req_pid).profile_id

    def get_capabilities(self, model_name: str | None = None) -> ModelCapabilities:
        prof = get_model_profile(self._effective_profile_id())
        return ModelCapabilities(
            text=prof.supports_text,
            vision=prof.supports_vision,
            structured_json=prof.supports_structured_json,
            streaming=prof.supports_streaming,
            embeddings=False,
            context_window=prof.context_limit,
        )

    async def list_models(self) -> list[ModelInfo]:
        status = model_manager.status(
            weights_path=self.config.base_url,
            profile_id=self.config.profile_id or "auto",
            preference=self.config.optimization_preference,
        )
        out: list[ModelInfo] = []
        for p in status.get("profiles", []):
            tag = "Installed & Ready" if p["installed"] else ("Not Suitable" if not p["fits_hardware"] else "Download Required")
            if p.get("recommended"):
                tag = "Recommended · " + tag
            prof = get_model_profile(p["profile_id"])
            out.append(
                ModelInfo(
                    id=p["profile_id"],
                    name=f"{p['display_name']} ({p['base_model_id']}) [{tag}]",
                    capabilities=ModelCapabilities(
                        text=prof.supports_text,
                        vision=prof.supports_vision,
                        structured_json=prof.supports_structured_json,
                        streaming=prof.supports_streaming,
                        embeddings=False,
                        context_window=prof.context_limit,
                    ),
                )
            )
        return out

    async def check_connection(self) -> ProviderTestResponse:
        t0 = time.perf_counter()
        status = model_manager.status(
            weights_path=self.config.base_url,
            profile_id=self.config.profile_id or "auto",
            preference=self.config.optimization_preference,
        )
        models = await self.list_models()
        latency = round((time.perf_counter() - t0) * 1000, 1)
        resolved_pid = status.get("resolved_profile_id") or "garrf-anna-9b"
        prof = get_model_profile(resolved_pid)

        if status["ready"]:
            msg = f"{prof.model_profile_name} ready on {status['device_label']} (weights at {status['weights_dir']})."
        else:
            msg = f"{prof.model_profile_name}: " + " ".join(status["issues"])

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
                self.config.profile_id or "auto",
                self.config.optimization_preference,
            )
        except LocalModelNotReadyError as exc:
            raise ProviderError(str(exc), status_code=503, code="local_model_not_ready") from exc
        except Exception as exc:
            raise ProviderError(f"Local Anna GARRF inference failed: {exc}", status_code=500) from exc
        finally:
            if request_id:
                self._cancel_events.pop(request_id, None)

    async def generate_embedding(self, texts: list[str]) -> list[list[float]]:
        raise ProviderError(
            "Local embeddings are handled by the retrieval module rather than Qwen3.5 generation.",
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
