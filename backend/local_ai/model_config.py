"""Hardware-adaptive Anna GARRF AI local model profiles backed by Qwen/Qwen3.5 checkpoints."""

from pathlib import Path
from typing import Literal
from pydantic import BaseModel

from ..config import NEXTGEN_DIR


DEFAULT_MODELS_DIR = NEXTGEN_DIR / "models"
DEFAULT_MODELS_ROOT = DEFAULT_MODELS_DIR / "garrf-anna-9b"

OptimizationPreference = Literal["fastest", "balanced", "highest_quality"]


class LocalModelProfile(BaseModel):
    model_config = {"protected_namespaces": ()}
    profile_id: str
    product_name: str = "Anna GARRF AI"
    model_profile_name: str
    tier_label: str
    parameter_count_b: float
    active_parameters_b: float = 0.0
    base_model_id: str
    hf_repo_url: str
    pinned_revision: str = "main"
    local_weights_path: str
    legacy_weights_path: str = ""
    license_name: str = "Apache-2.0"
    attribution: str
    context_limit: int = 32768
    default_max_tokens: int = 1024
    default_temperature: float = 0.3
    estimated_disk_gb: float
    min_ram_cpu_gb: float
    recommended_ram_cpu_gb: float
    min_vram_4bit_gb: float
    min_vram_fp16_gb: float
    recommended_precision: str = "bf16_or_4bit"
    supports_text: bool = True
    supports_vision: bool = True
    supports_structured_json: bool = True
    supports_streaming: bool = True
    prompt_compact_mode: bool = False


def _make_attribution(model_id: str) -> str:
    return (
        f"Powered by {model_id} pretrained multimodal weights (Apache-2.0). "
        "Anna GARRF AI integrates teaching orchestration, RAG, slide generation, and classroom delivery."
    )


LOCAL_MODEL_PROFILES: dict[str, LocalModelProfile] = {
    "anna-garrf-nano": LocalModelProfile(
        profile_id="anna-garrf-nano",
        model_profile_name="Anna GARRF Lite (0.8B)",
        tier_label="Ultra-Lite · 0.8B",
        parameter_count_b=0.8,
        active_parameters_b=0.8,
        base_model_id="Qwen/Qwen3.5-0.8B",
        hf_repo_url="https://huggingface.co/Qwen/Qwen3.5-0.8B",
        local_weights_path=str(DEFAULT_MODELS_DIR / "anna-garrf-nano"),
        attribution=_make_attribution("Qwen/Qwen3.5-0.8B"),
        estimated_disk_gb=2.2,
        min_ram_cpu_gb=6.0,
        recommended_ram_cpu_gb=8.0,
        min_vram_4bit_gb=2.0,
        min_vram_fp16_gb=3.0,
        recommended_precision="fp32_or_4bit",
        default_max_tokens=800,
        prompt_compact_mode=True,
    ),
    "anna-garrf-lite": LocalModelProfile(
        profile_id="anna-garrf-lite",
        model_profile_name="Anna GARRF Lite (2B)",
        tier_label="Lite · 2B",
        parameter_count_b=2.0,
        active_parameters_b=2.0,
        base_model_id="Qwen/Qwen3.5-2B",
        hf_repo_url="https://huggingface.co/Qwen/Qwen3.5-2B",
        local_weights_path=str(DEFAULT_MODELS_DIR / "anna-garrf-lite"),
        attribution=_make_attribution("Qwen/Qwen3.5-2B"),
        estimated_disk_gb=5.0,
        min_ram_cpu_gb=8.0,
        recommended_ram_cpu_gb=12.0,
        min_vram_4bit_gb=3.0,
        min_vram_fp16_gb=5.5,
        recommended_precision="fp32_or_4bit",
        default_max_tokens=900,
        prompt_compact_mode=True,
    ),
    "anna-garrf-standard": LocalModelProfile(
        profile_id="anna-garrf-standard",
        model_profile_name="Anna GARRF Standard (4B)",
        tier_label="Standard · 4B",
        parameter_count_b=4.0,
        active_parameters_b=4.0,
        base_model_id="Qwen/Qwen3.5-4B",
        hf_repo_url="https://huggingface.co/Qwen/Qwen3.5-4B",
        local_weights_path=str(DEFAULT_MODELS_DIR / "anna-garrf-standard"),
        attribution=_make_attribution("Qwen/Qwen3.5-4B"),
        estimated_disk_gb=9.5,
        min_ram_cpu_gb=14.0,
        recommended_ram_cpu_gb=16.0,
        min_vram_4bit_gb=4.5,
        min_vram_fp16_gb=9.5,
        recommended_precision="bf16_or_4bit",
        default_max_tokens=1100,
        prompt_compact_mode=True,
    ),
    "garrf-anna-9b": LocalModelProfile(
        profile_id="garrf-anna-9b",
        model_profile_name="Anna GARRF 9B",
        tier_label="Advanced · 9B",
        parameter_count_b=9.0,
        active_parameters_b=9.0,
        base_model_id="Qwen/Qwen3.5-9B",
        hf_repo_url="https://huggingface.co/Qwen/Qwen3.5-9B",
        local_weights_path=str(DEFAULT_MODELS_ROOT),
        legacy_weights_path=str(DEFAULT_MODELS_DIR / "anna-garrf-advanced"),
        attribution=_make_attribution("Qwen/Qwen3.5-9B"),
        estimated_disk_gb=20.0,
        min_ram_cpu_gb=22.0,
        recommended_ram_cpu_gb=32.0,
        min_vram_4bit_gb=7.5,
        min_vram_fp16_gb=20.0,
        recommended_precision="bf16_or_4bit",
        default_max_tokens=1400,
    ),
    "anna-garrf-professional": LocalModelProfile(
        profile_id="anna-garrf-professional",
        model_profile_name="Anna GARRF Professional (27B)",
        tier_label="Professional · 27B",
        parameter_count_b=27.0,
        active_parameters_b=27.0,
        base_model_id="Qwen/Qwen3.5-27B",
        hf_repo_url="https://huggingface.co/Qwen/Qwen3.5-27B",
        local_weights_path=str(DEFAULT_MODELS_DIR / "anna-garrf-professional"),
        attribution=_make_attribution("Qwen/Qwen3.5-27B"),
        estimated_disk_gb=56.0,
        min_ram_cpu_gb=48.0,
        recommended_ram_cpu_gb=64.0,
        min_vram_4bit_gb=16.5,
        min_vram_fp16_gb=56.0,
        recommended_precision="bf16_or_4bit",
        default_max_tokens=1600,
    ),
    "anna-garrf-institutional": LocalModelProfile(
        profile_id="anna-garrf-institutional",
        model_profile_name="Anna GARRF Institutional (35B-A3B)",
        tier_label="Institutional · 35B MoE",
        parameter_count_b=35.0,
        active_parameters_b=3.0,
        base_model_id="Qwen/Qwen3.5-35B-A3B",
        hf_repo_url="https://huggingface.co/Qwen/Qwen3.5-35B-A3B",
        local_weights_path=str(DEFAULT_MODELS_DIR / "anna-garrf-institutional"),
        attribution=_make_attribution("Qwen/Qwen3.5-35B-A3B"),
        estimated_disk_gb=72.0,
        min_ram_cpu_gb=64.0,
        recommended_ram_cpu_gb=96.0,
        min_vram_4bit_gb=22.0,
        min_vram_fp16_gb=72.0,
        recommended_precision="bf16_or_4bit",
        default_max_tokens=1800,
    ),
}

PROFILE_ALIASES: dict[str, str] = {
    "anna-garrf-9b": "garrf-anna-9b",
    "anna-garrf-advanced": "garrf-anna-9b",
    "0.8b": "anna-garrf-nano",
    "2b": "anna-garrf-lite",
    "4b": "anna-garrf-standard",
    "9b": "garrf-anna-9b",
    "27b": "anna-garrf-professional",
    "35b": "anna-garrf-institutional",
}

GARRF_ANNA_9B_PROFILE = LOCAL_MODEL_PROFILES["garrf-anna-9b"]


def get_model_profile(profile_id: str = "garrf-anna-9b") -> LocalModelProfile:
    key = (profile_id or "garrf-anna-9b").strip().lower()
    key = PROFILE_ALIASES.get(key, key)
    return LOCAL_MODEL_PROFILES.get(key, GARRF_ANNA_9B_PROFILE)


def resolve_weights_dir(custom_dir: str = "", profile_id: str = "garrf-anna-9b") -> Path:
    if custom_dir and custom_dir.strip():
        return Path(custom_dir).expanduser().resolve()
    prof = get_model_profile(profile_id)
    primary = Path(prof.local_weights_path)
    if primary.exists():
        return primary
    if prof.legacy_weights_path:
        legacy = Path(prof.legacy_weights_path)
        if legacy.exists():
            return legacy
    return primary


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
