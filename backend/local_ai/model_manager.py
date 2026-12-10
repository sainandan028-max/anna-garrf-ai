"""Persistent lazy memory-aware model manager for hardware-adaptive Anna GARRF Qwen3.5 models."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

from .benchmark import get_cached_benchmarks, mark_profile_oom
from .hardware_detection import detect_hardware_and_runtime
from .model_config import (
    OptimizationPreference,
    get_model_profile,
    resolve_weights_dir,
)
from .recommender import recommend_models


class LocalModelNotReadyError(RuntimeError):
    """Raised when local weights, packages, or hardware cannot run the selected local profile."""


class ModelManager:
    """Thread-safe singleton holding at most one loaded local multimodal model instance."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._infer_lock = threading.Lock()
        self._model: Any = None
        self._processor: Any = None
        self._loaded_path: str = ""
        self._loaded_profile_id: str = ""
        self._selected_profile_id: str = "auto"
        self._optimization_preference: OptimizationPreference = "balanced"
        self._device: str = "cpu"
        self._last_precision: str = ""

    def set_selection(
        self,
        profile_id: str = "auto",
        preference: OptimizationPreference = "balanced",
    ) -> dict[str, Any]:
        with self._lock:
            self._selected_profile_id = profile_id or "auto"
            self._optimization_preference = preference
        return self.status()

    def status(
        self,
        weights_path: str = "",
        profile_id: str = "",
        preference: OptimizationPreference | None = None,
    ) -> dict[str, Any]:
        pref = preference or self._optimization_preference
        requested = (profile_id or self._selected_profile_id or "auto").strip()
        base_hw = detect_hardware_and_runtime(weights_path=weights_path, profile_id="garrf-anna-9b")
        benchmarks = get_cached_benchmarks(base_hw["hardware_fingerprint"])
        rec = recommend_models(base_hw, preference=pref, benchmarks=benchmarks)

        resolved_pid = (
            rec.get("recommended_profile_id") or "garrf-anna-9b"
            if requested == "auto"
            else get_model_profile(requested).profile_id
        )
        info = detect_hardware_and_runtime(weights_path=weights_path, profile_id=resolved_pid)
        rec_profile_info = next((p for p in rec["profiles"] if p["profile_id"] == resolved_pid), None)
        if rec_profile_info:
            info["hardware_sufficient"] = bool(rec_profile_info["fits_hardware"])
            info["ready"] = bool(
                info["weights_present"]
                and info["runtime_packages"]["torch"]
                and info["runtime_packages"]["transformers"]
                and rec_profile_info["fits_hardware"]
            )
            info["recommended_precision"] = rec_profile_info["recommended_precision"]

        info["selected_profile_id"] = requested
        info["resolved_profile_id"] = resolved_pid
        info["optimization_preference"] = pref
        info["recommended_profile_id"] = rec["recommended_profile_id"]
        info["recommendation_summary"] = rec["recommendation_summary"]
        info["profiles"] = rec["profiles"]
        info["benchmarks"] = benchmarks
        info["model_loaded"] = self._model is not None
        info["loaded_profile_id"] = self._loaded_profile_id if self._model is not None else None
        info["loaded_device"] = self._device if self._model is not None else None
        info["loaded_precision"] = self._last_precision if self._model is not None else None
        return info

    def load_model(
        self,
        weights_path: str = "",
        precision: str = "auto",
        profile_id: str = "auto",
        preference: OptimizationPreference = "balanced",
    ) -> tuple[Any, Any, str]:
        with self._lock:
            status_info = self.status(weights_path=weights_path, profile_id=profile_id, preference=preference)
            resolved_pid = status_info["resolved_profile_id"]
            prof = get_model_profile(resolved_pid)
            target_dir: Path = resolve_weights_dir(weights_path, profile_id=resolved_pid)

            if self._model is not None and self._loaded_path == str(target_dir) and self._loaded_profile_id == resolved_pid:
                return self._model, self._processor, self._device

            if not status_info["runtime_packages"]["transformers"] or not status_info["runtime_packages"]["torch"]:
                raise LocalModelNotReadyError(
                    "PyTorch / Transformers runtime is incomplete. Install 'torch', 'transformers', 'accelerate', and 'safetensors'."
                )
            if not status_info["weights_present"]:
                raise LocalModelNotReadyError(
                    f"{prof.model_profile_name} ({prof.base_model_id}) weights are missing at '{target_dir}'. "
                    f"Run download_garrf_anna_model.py --profile {resolved_pid} --approve-download first."
                )
            if not status_info["hardware_sufficient"] and not weights_path:
                raise LocalModelNotReadyError(
                    f"{prof.model_profile_name} exceeds safe memory limits for this computer. "
                    f"Recommended profile: {status_info['recommended_profile_id'] or 'Use Online API mode'}."
                )

            # Unload previous model instance before loading another profile
            if self._model is not None:
                self._unload_unlocked()

            import torch
            from transformers import AutoModelForImageTextToText, AutoProcessor  # type: ignore[import-not-found]

            load_kwargs: dict[str, Any] = {
                "local_files_only": True,
                "trust_remote_code": False,
            }
            if status_info["cuda_available"]:
                eff_prec = precision if precision != "auto" else status_info["recommended_precision"]
                if eff_prec == "bf16":
                    load_kwargs["torch_dtype"] = torch.bfloat16
                    load_kwargs["device_map"] = "auto"
                elif eff_prec == "4bit_nf4" and status_info["runtime_packages"]["bitsandbytes"]:
                    from transformers import BitsAndBytesConfig  # type: ignore[import-not-found]

                    load_kwargs["quantization_config"] = BitsAndBytesConfig(load_in_4bit=True)
                    load_kwargs["device_map"] = "auto"
                else:
                    load_kwargs["torch_dtype"] = torch.float16
                    load_kwargs["device_map"] = "auto"
                self._device = "cuda"
                self._last_precision = eff_prec
            elif status_info.get("mps_available"):
                load_kwargs["torch_dtype"] = torch.float16
                self._device = "mps"
                self._last_precision = "fp16"
            else:
                # Never pass CUDA-only BitsAndBytesConfig on CPU-only hosts
                load_kwargs["torch_dtype"] = torch.float32
                self._device = "cpu"
                self._last_precision = "fp32"

            try:
                self._processor = AutoProcessor.from_pretrained(
                    str(target_dir),
                    local_files_only=True,
                    trust_remote_code=False,
                )
                self._model = AutoModelForImageTextToText.from_pretrained(
                    str(target_dir),
                    **load_kwargs,
                )
                if self._device == "mps":
                    self._model = self._model.to("mps")
                self._model.eval()
                self._loaded_path = str(target_dir)
                self._loaded_profile_id = resolved_pid
                return self._model, self._processor, self._device
            except (MemoryError, RuntimeError) as exc:
                self._unload_unlocked()
                msg = str(exc)
                if "out of memory" in msg.lower() or isinstance(exc, MemoryError):
                    mark_profile_oom(status_info["hardware_fingerprint"], resolved_pid, msg[:240])
                    raise LocalModelNotReadyError(
                        f"Out of memory while loading {prof.model_profile_name}. Select a smaller profile or Online API mode."
                    ) from exc
                raise

    def _unload_unlocked(self) -> bool:
        if self._model is None and self._processor is None:
            return False
        self._model = None
        self._processor = None
        self._loaded_path = ""
        self._loaded_profile_id = ""
        self._last_precision = ""
        try:
            import gc
            import torch

            gc.collect()
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception:
            pass
        return True

    def unload_model(self) -> bool:
        with self._lock:
            return self._unload_unlocked()

    @property
    def inference_lock(self) -> threading.Lock:
        return self._infer_lock


model_manager = ModelManager()
