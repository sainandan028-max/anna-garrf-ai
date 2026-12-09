"""Validated request and response schemas for the two-mode GARRF-Anna NextGen API."""

from typing import Any, Literal, Optional
from pydantic import BaseModel, Field, SecretStr


# Two primary user-facing AI execution modes (+ internal institutional override support)
ExecutionMode = Literal["garrf_anna_ai", "online_api"]
ProviderType = Literal[
    "huggingface_qwen35_9b",
    "institutional_server",
    "gemini",
    "openai",
    "anthropic",
    "openrouter",
    "custom_openai",
]


class ModelCapabilities(BaseModel):
    text: bool = True
    vision: bool = False
    structured_json: bool = True
    streaming: bool = True
    embeddings: bool = False
    context_window: int = 32768


class ModelInfo(BaseModel):
    id: str
    name: str
    size_bytes: Optional[int] = None
    capabilities: ModelCapabilities


class ProviderConnectionConfig(BaseModel):
    mode: ExecutionMode
    provider: ProviderType
    model: str = ""
    profile_id: str = "auto"
    optimization_preference: Literal["fastest", "balanced", "highest_quality"] = "balanced"
    base_url: str = ""
    api_key: Optional[SecretStr] = None
    timeout_seconds: float = Field(default=60.0, ge=5.0, le=300.0)
    max_tokens: int = Field(default=1024, ge=64, le=16384)
    temperature: float = Field(default=0.3, ge=0.0, le=2.0)
    explicit_online_consent: bool = False


class ProviderTestResponse(BaseModel):
    ok: bool
    mode: ExecutionMode
    provider: ProviderType
    endpoint: str
    message: str
    models: list[ModelInfo] = Field(default_factory=list)
    selected_model_capabilities: Optional[ModelCapabilities] = None
    latency_ms: Optional[float] = None


class ChatMessage(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str
    image_base64: Optional[str] = None
    image_mime_type: Optional[str] = "image/png"


class ChatRequest(BaseModel):
    request_id: Optional[str] = None
    config: ProviderConnectionConfig
    messages: list[ChatMessage] = Field(min_length=1)
    structured_schema: Optional[dict[str, Any]] = None


class ChatResponse(BaseModel):
    request_id: str
    mode: ExecutionMode
    provider: ProviderType
    model: str
    content: str
    structured_data: Optional[dict[str, Any]] = None
    capabilities: ModelCapabilities
    latency_ms: float
    usage: dict[str, Any] = Field(default_factory=dict)


class HealthResponse(BaseModel):
    status: str
    service: str
    milestone: str
    local_profile: str
