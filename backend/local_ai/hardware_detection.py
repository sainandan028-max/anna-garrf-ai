"""Hardware, PyTorch/Transformers runtime, and GARRF-Anna 9B readiness detection."""

import ctypes
import importlib.util
import platform
import shutil
from pathlib import Path
from typing import Any

from .model_config import GARRF_ANNA_9B_PROFILE, check_local_weights_present, resolve_weights_dir


def _total_ram_gb() -> float:
    try:
        if platform.system() == "Windows":
            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            stat = MEMORYSTATUSEX()
            stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat))
            return round(stat.ullTotalPhys / (1024**3), 2)
        with open("/proc/meminfo", "r", encoding="utf-8") as f:
            for line in f:
                if line.startswith("MemTotal:"):
                    kb = int(line.split()[1])
                    return round(kb / (1024**2), 2)
    except Exception:
        pass
    return 0.0


def detect_hardware_and_runtime(weights_path: str = "") -> dict[str, Any]:
    """Inspect OS, CPU, RAM, GPU/CUDA, Transformers stack, and local model files."""
    ram_gb = _total_ram_gb()
    w_dir = resolve_weights_dir(weights_path)
    weights_ok, missing_files = check_local_weights_present(w_dir)

    disk_target = w_dir if w_dir.exists() else w_dir.parent.parent
    try:
        disk_free_gb = round(shutil.disk_usage(disk_target).free / (1024**3), 2)
    except Exception:
        disk_free_gb = 0.0

    has_torch = importlib.util.find_spec("torch") is not None
    has_transformers = importlib.util.find_spec("transformers") is not None
    has_accelerate = importlib.util.find_spec("accelerate") is not None
    has_bitsandbytes = importlib.util.find_spec("bitsandbytes") is not None

    cuda_available = False
    gpu_name = None
    vram_gb = 0.0
    bf16_supported = False
    if has_torch:
        try:
            import torch

            cuda_available = bool(torch.cuda.is_available())
            if cuda_available:
                gpu_name = torch.cuda.get_device_name(0)
                props = torch.cuda.get_device_properties(0)
                vram_gb = round(props.total_memory / (1024**3), 2)
                bf16_supported = bool(getattr(torch.cuda, "is_bf16_supported", lambda: False)())
        except Exception:
            pass

    if cuda_available and vram_gb >= 20:
        recommended_precision = "bf16" if bf16_supported else "fp16"
        device_label = f"GPU ({gpu_name}, {vram_gb} GB VRAM)"
        hardware_sufficient = True
    elif cuda_available and vram_gb >= 8:
        recommended_precision = "4bit_nf4" if has_bitsandbytes else "fp16_offload"
        device_label = f"GPU ({gpu_name}, {vram_gb} GB VRAM)"
        hardware_sufficient = True
    elif ram_gb >= 16:
        recommended_precision = "cpu_fp32_or_int8"
        device_label = f"CPU ({platform.machine()}, {ram_gb} GB RAM — slow for 9B)"
        hardware_sufficient = True
    else:
        recommended_precision = "insufficient_for_9b"
        device_label = f"CPU ({platform.machine()}, {ram_gb} GB RAM)"
        hardware_sufficient = False

    ready = bool(weights_ok and has_torch and has_transformers and hardware_sufficient)
    issues: list[str] = []
    if not has_transformers:
        issues.append("Python package 'transformers' (plus 'accelerate' and 'safetensors') is not installed.")
    if not weights_ok:
        issues.append(
            f"GARRF-Anna 9B weights not found at '{w_dir}'. Run download_garrf_anna_model.py with explicit approval."
        )
    if not hardware_sufficient:
        issues.append(
            f"System RAM ({ram_gb} GB) without a CUDA GPU is insufficient for comfortable Qwen3.5-9B local inference "
            "(recommend >= 16 GB RAM or >= 8 GB VRAM GPU, or use Online API mode)."
        )

    return {
        "product_name": GARRF_ANNA_9B_PROFILE.product_name,
        "model_profile": GARRF_ANNA_9B_PROFILE.model_profile_name,
        "base_model_id": GARRF_ANNA_9B_PROFILE.base_model_id,
        "os": f"{platform.system()} {platform.release()}",
        "cpu_arch": platform.machine(),
        "system_ram_gb": ram_gb,
        "disk_free_gb": disk_free_gb,
        "cuda_available": cuda_available,
        "gpu_name": gpu_name,
        "vram_gb": vram_gb,
        "device_label": device_label,
        "recommended_precision": recommended_precision,
        "runtime_packages": {
            "torch": has_torch,
            "transformers": has_transformers,
            "accelerate": has_accelerate,
            "bitsandbytes": has_bitsandbytes,
        },
        "weights_dir": str(w_dir),
        "weights_present": weights_ok,
        "missing_files": missing_files,
        "hardware_sufficient": hardware_sufficient,
        "ready": ready,
        "issues": issues,
    }
