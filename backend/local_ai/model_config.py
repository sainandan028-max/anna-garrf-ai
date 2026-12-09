"""Branded Anna GARRF 9B model profile backed by Qwen/Qwen3.5-9B."""

from pathlib import Path
from pydantic import BaseModel

from ..config import NEXTGEN_DIR


DEFAULT_MODELS_ROOT = NEXTGEN_DIR / "models" / "garrf-anna-9b"


class LocalModelProfile(BaseModel):
    model_config = {"protected_namespaces": ()}
    product_name: str = "Anna GARRF AI"
    model_profile_name: str = "Anna GARRF 9B"
    base_model_id: str = "Qwen/Qwen3.5-9B"
    hf_repo_url: str = "https://huggingface.co/Qwen/Qwen3.5-9B"
    pinned_revision: str = "main"
    local_weights_path: str = str(DEFAULT_MODELS_ROOT)
    license_name: str = "Apache-2.0"
    attribution: str = (
        "Powered by Qwen/Qwen3.5-9B pretrained multimodal weights (Apache-2.0). "
        "Anna GARRF AI integrates teaching orchestration, RAG, slide generation, and classroom delivery."
    )
    context_limit: int = 32768
    default_max_tokens: int = 1024
    default_temperature: float = 0.3
    recommended_precision: str = "bf16_or_4bit"
    supports_text: bool = True
    supports_vision: bool = True
    supports_structured_json: bool = True
    supports_streaming: bool = True


GARRF_ANNA_9B_PROFILE = LocalModelProfile()


def resolve_weights_dir(custom_dir: str = "") -> Path:
    return Path(custom_dir).expanduser().resolve() if custom_dir else Path(GARRF_ANNA_9B_PROFILE.local_weights_path)


def check_local_weights_present(weights_dir: Path) -> tuple[bool, list[str]]:
    """Verify whether essential Hugging Face model config and weight files exist locally."""
    if not weights_dir.exists() or not weights_dir.is_dir():
        return False, ["Model directory does not exist."]
    missing: list[str] = []
    if not (weights_dir / "config.json").exists():
        missing.append("config.json")
    has_weights = any(weights_dir.glob("*.safetensors")) or any(weights_dir.glob("*.bin"))
    if not has_weights:
        missing.append("*.safetensors model weight shards")
    has_tokenizer = (weights_dir / "tokenizer.json").exists() or (weights_dir / "tokenizer_config.json").exists()
    if not has_tokenizer:
        missing.append("tokenizer files")
    return len(missing) == 0, missing
