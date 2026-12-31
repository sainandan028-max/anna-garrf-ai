"""Persistent lazy model manager for GARRF-Anna 9B (Qwen/Qwen3.5-9B) offline inference."""

import threading
from pathlib import Path
from typing import Any

from .hardware_detection import detect_hardware_and_runtime
from .model_config import GARRF_ANNA_9B_PROFILE, resolve_weights_dir


class LocalModelNotReadyError(RuntimeError):
    """Raised when local weights, packages, or hardware cannot run GARRF-Anna 9B."""


class ModelManager:
    """Thread-safe singleton holding at most one loaded local multimodal model instance."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._infer_lock = threading.Lock()
        self._model: Any = None
        self._processor: Any = None
        self._loaded_path: str = ""
        self._device: str = "cpu"

    def status(self, weights_path: str = "") -> dict[str, Any]:
        info = detect_hardware_and_runtime(weights_path)
        info["model_loaded"] = self._model is not None
        info["loaded_device"] = self._device if self._model is not None else None
        return info

    def load_model(self, weights_path: str = "", precision: str = "auto") -> tuple[Any, Any, str]:
        with self._lock:
            target_dir: Path = resolve_weights_dir(weights_path)
            if self._model is not None and self._loaded_path == str(target_dir):
                return self._model, self._processor, self._device

            info = detect_hardware_and_runtime(str(target_dir))
            if not info["runtime_packages"]["transformers"] or not info["runtime_packages"]["torch"]:
                raise LocalModelNotReadyError(
                    "Transformers / PyTorch runtime is incomplete. Install 'transformers', 'accelerate', and 'safetensors'."
                )
            if not info["weights_present"]:
                raise LocalModelNotReadyError(
                    f"GARRF-Anna 9B local weights are missing at '{target_dir}'. "
                    f"Missing: {', '.join(info['missing_files'])}. Run download_garrf_anna_model.py first."
                )

            import torch
            from transformers import AutoModelForImageTextToText, AutoProcessor

            load_kwargs: dict[str, Any] = {
                "local_files_only": True,
                "trust_remote_code": False,
            }
            if info["cuda_available"]:
                if precision in ("bf16", "auto") and info["vram_gb"] >= 20:
                    load_kwargs["torch_dtype"] = torch.bfloat16
                    load_kwargs["device_map"] = "auto"
                elif precision == "4bit_nf4" or (precision == "auto" and info["vram_gb"] < 20):
                    if info["runtime_packages"]["bitsandbytes"]:
                        from transformers import BitsAndBytesConfig

                        load_kwargs["quantization_config"] = BitsAndBytesConfig(load_in_4bit=True)
                        load_kwargs["device_map"] = "auto"
                    else:
                        load_kwargs["torch_dtype"] = torch.float16
                        load_kwargs["device_map"] = "auto"
                self._device = "cuda"
            else:
                load_kwargs["torch_dtype"] = torch.float32
                self._device = "cpu"

            # Never download during ordinary offline inference (local_files_only=True)
            self._processor = AutoProcessor.from_pretrained(
                str(target_dir),
                local_files_only=True,
                trust_remote_code=False,
            )
            self._model = AutoModelForImageTextToText.from_pretrained(
                str(target_dir),
                **load_kwargs,
            )
            self._model.eval()
            self._loaded_path = str(target_dir)
            return self._model, self._processor, self._device

    def unload_model(self) -> bool:
        with self._lock:
            if self._model is None:
                return False
            self._model = None
            self._processor = None
            self._loaded_path = ""
            try:
                import gc
                import torch

                gc.collect()
                if torch.cuda.is_available():
                    torch.cuda.empty_cache()
            except Exception:
                pass
            return True

    @property
    def inference_lock(self) -> threading.Lock:
        return self._infer_lock


model_manager = ModelManager()
