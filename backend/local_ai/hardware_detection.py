"""Reliable OS, CPU, RAM, GPU/VRAM, quantization, and runtime capability detection."""

from __future__ import annotations

import ctypes
import hashlib
import importlib.util
import os
import platform
import shutil
import subprocess
from typing import Any

from .model_config import LOCAL_MODEL_PROFILES, check_local_weights_present, resolve_weights_dir


def _memory_stats_gb() -> tuple[float, float]:
    """Return (total_physical_ram_gb, available_physical_ram_gb)."""
    try:
        sys_name = platform.system()
        if sys_name == "Windows":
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
            return round(stat.ullTotalPhys / (1024**3), 2), round(stat.ullAvailPhys / (1024**3), 2)

        total_kb = 0
        avail_kb = 0
        with open("/proc/meminfo", "r", encoding="utf-8") as f:
            for line in f:
                if line.startswith("MemTotal:"):
                    total_kb = int(line.split()[1])
                elif line.startswith("MemAvailable:"):
                    avail_kb = int(line.split()[1])
        return round(total_kb / (1024**2), 2), round((avail_kb or total_kb) / (1024**2), 2)
    except Exception:
        return 0.0, 0.0


def _detect_cpu_info() -> dict[str, Any]:
    arch = platform.machine() or "unknown"
    logical_threads = os.cpu_count() or 1
    physical_cores = max(1, logical_threads // 2) if arch.lower() in ("amd64", "x86_64", "x64") else logical_threads
    vendor = "Unknown"
    model = platform.processor() or "Unknown CPU"
    features: list[str] = []

    sys_name = platform.system()
    if sys_name == "Windows":
        try:
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"HARDWARE\DESCRIPTION\System\CentralProcessor\0",
            ) as key:
                name_val, _ = winreg.QueryValueEx(key, "ProcessorNameString")
                vendor_val, _ = winreg.QueryValueEx(key, "VendorIdentifier")
                if name_val:
                    model = str(name_val).strip()
                if vendor_val:
                    vendor = str(vendor_val).strip()
        except Exception:
            pass
        # Probe key SIMD instruction flags via Win32 IsProcessorFeaturePresent
        try:
            k32 = ctypes.windll.kernel32
            win_flags = {
                "SSE3": 13,
                "AVX": 39,
                "AVX2": 40,
                "AVX512F": 41,
            }
            for label, code in win_flags.items():
                if k32.IsProcessorFeaturePresent(code):
                    features.append(label)
        except Exception:
            pass
    elif sys_name == "Linux":
        try:
            with open("/proc/cpuinfo", "r", encoding="utf-8") as f:
                txt = f.read()
            for ln in txt.splitlines():
                if ln.startswith("model name") and ":" in ln:
                    model = ln.split(":", 1)[1].strip()
                elif ln.startswith("vendor_id") and ":" in ln:
                    vendor = ln.split(":", 1)[1].strip()
                elif ln.startswith("cpu cores") and ":" in ln:
                    physical_cores = int(ln.split(":", 1)[1].strip())
                elif ln.startswith("flags") and ":" in ln and not features:
                    fl = set(ln.split(":", 1)[1].split())
                    for tag in ("sse4_2", "avx", "avx2", "fma", "avx512f", "asimd", "neon"):
                        if tag in fl:
                            features.append(tag.upper())
        except Exception:
            pass
    elif sys_name == "Darwin" and "arm64" in arch.lower():
        vendor = "Apple"
        features.append("NEON")

    if "GenuineIntel" in vendor or "Intel" in model:
        vendor = "Intel"
    elif "AuthenticAMD" in vendor or "AMD" in model:
        vendor = "AMD"

    return {
        "cpu_arch": arch,
        "cpu_vendor": vendor,
        "cpu_model": model,
        "cpu_physical_cores": physical_cores,
        "cpu_logical_threads": logical_threads,
        "cpu_instruction_sets": sorted(set(features)),
    }


def _detect_nvidia_smi() -> tuple[str | None, float, float]:
    """Query nvidia-smi without importing torch so CUDA GPUs are visible even before torch install."""
    smi = shutil.which("nvidia-smi")
    if not smi:
        return None, 0.0, 0.0
    try:
        out = subprocess.check_output(
            [smi, "--query-gpu=name,memory.total,memory.free", "--format=csv,noheader,nounits"],
            text=True,
            timeout=3,
        ).strip()
        if not out:
            return None, 0.0, 0.0
        first = out.splitlines()[0].split(",")
        name = first[0].strip()
        total_gb = round(float(first[1].strip()) / 1024.0, 2)
        free_gb = round(float(first[2].strip()) / 1024.0, 2)
        return name, total_gb, free_gb
    except Exception:
        return None, 0.0, 0.0


def _detect_gpu_info(has_torch: bool) -> dict[str, Any]:
    cuda_available = False
    mps_available = False
    gpu_name: str | None = None
    gpu_vendor = "None"
    gpu_is_integrated = False
    gpu_backend = "cpu"
    vram_gb = 0.0
    available_vram_gb = 0.0
    bf16_supported = False
    fp16_supported = False

    if has_torch:
        try:
            import torch

            cuda_available = bool(torch.cuda.is_available())
            if cuda_available:
                gpu_name = torch.cuda.get_device_name(0)
                props = torch.cuda.get_device_properties(0)
                vram_gb = round(props.total_memory / (1024**3), 2)
                try:
                    free_b, _ = torch.cuda.mem_get_info(0)
                    available_vram_gb = round(free_b / (1024**3), 2)
                except Exception:
                    available_vram_gb = vram_gb
                bf16_supported = bool(getattr(torch.cuda, "is_bf16_supported", lambda: False)())
                fp16_supported = True
                gpu_backend = "cuda"
            elif hasattr(torch.backends, "mps") and torch.backends.mps.is_available():
                mps_available = True
                gpu_name = "Apple Silicon Unified GPU"
                gpu_vendor = "Apple"
                gpu_backend = "mps"
                fp16_supported = True
        except Exception:
            pass

    if not cuda_available and not mps_available:
        smi_name, smi_total, smi_free = _detect_nvidia_smi()
        if smi_name:
            gpu_name = smi_name
            gpu_vendor = "NVIDIA"
            vram_gb = smi_total
            available_vram_gb = smi_free
            gpu_backend = "nvidia_driver_no_cuda_torch" if has_torch else "nvidia_driver"
        elif platform.system() == "Windows":
            # Identify integrated graphics honestly without fabricating dedicated VRAM
            try:
                out = subprocess.check_output(
                    ["powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_VideoController | Select-Object -First 1 -ExpandProperty Name)"],
                    text=True,
                    timeout=3,
                ).strip()
                if out:
                    gpu_name = out
                    low = out.lower()
                    if any(k in low for k in ("intel", "uhd", "iris", "radeon(tm) graphics", "microsoft basic")):
                        gpu_is_integrated = True
                        gpu_vendor = "Intel" if "intel" in low else ("AMD" if "amd" in low or "radeon" in low else "Unknown")
                        vram_gb = 0.0
                        available_vram_gb = 0.0
            except Exception:
                pass

    if gpu_name and gpu_vendor == "None":
        low = gpu_name.lower()
        if "nvidia" in low or "geforce" in low or "rtx" in low or "quadro" in low or "tesla" in low or "a100" in low or "l4" in low:
            gpu_vendor = "NVIDIA"
        elif "amd" in low or "radeon" in low:
            gpu_vendor = "AMD"
        elif "intel" in low:
            gpu_vendor = "Intel"

    return {
        "cuda_available": cuda_available,
        "mps_available": mps_available,
        "gpu_vendor": gpu_vendor,
        "gpu_name": gpu_name,
        "gpu_is_integrated": gpu_is_integrated,
        "gpu_backend": gpu_backend,
        "vram_gb": vram_gb,
        "available_vram_gb": available_vram_gb,
        "bf16_supported": bf16_supported,
        "fp16_supported": fp16_supported,
    }


def detect_installed_profiles() -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for pid, prof in LOCAL_MODEL_PROFILES.items():
        w_dir = resolve_weights_dir("", profile_id=pid)
        ok, missing = check_local_weights_present(w_dir)
        out[pid] = {
            "installed": ok,
            "weights_dir": str(w_dir),
            "missing_files": missing,
        }
    return out


def compute_hardware_fingerprint(hw: dict[str, Any]) -> str:
    raw = "|".join([
        str(hw.get("os", "")),
        str(hw.get("cpu_model", "")),
        str(hw.get("system_ram_gb", 0)),
        str(hw.get("gpu_name", "")),
        str(hw.get("vram_gb", 0)),
        str(hw.get("cuda_available", False)),
    ])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def detect_hardware_and_runtime(weights_path: str = "", profile_id: str = "garrf-anna-9b") -> dict[str, Any]:
    """Inspect OS, CPU, RAM, GPU/VRAM, Transformers stack, and local model installations."""
    total_ram_gb, avail_ram_gb = _memory_stats_gb()
    cpu = _detect_cpu_info()

    has_torch = importlib.util.find_spec("torch") is not None
    has_transformers = importlib.util.find_spec("transformers") is not None
    has_accelerate = importlib.util.find_spec("accelerate") is not None
    has_bitsandbytes = importlib.util.find_spec("bitsandbytes") is not None
    has_safetensors = importlib.util.find_spec("safetensors") is not None

    gpu = _detect_gpu_info(has_torch)
    installed_profiles = detect_installed_profiles()

    w_dir = resolve_weights_dir(weights_path, profile_id=profile_id)
    weights_ok, missing_files = check_local_weights_present(w_dir)

    disk_target = w_dir if w_dir.exists() else w_dir.parent.parent
    try:
        disk_free_gb = round(shutil.disk_usage(disk_target).free / (1024**3), 2)
    except Exception:
        disk_free_gb = 0.0

    supported_precisions: list[str] = ["fp32"]
    supported_quantizations: list[str] = []
    if gpu["bf16_supported"]:
        supported_precisions.insert(0, "bf16")
    if gpu["fp16_supported"]:
        supported_precisions.append("fp16")
    if gpu["cuda_available"] and has_bitsandbytes:
        supported_quantizations.extend(["4bit_nf4", "8bit_int8"])

    if gpu["cuda_available"]:
        recommended_precision = (
            "bf16"
            if gpu["bf16_supported"] and gpu["vram_gb"] >= 20
            else ("4bit_nf4" if has_bitsandbytes else "fp16")
        )
        device_label = f"GPU ({gpu['gpu_name']}, {gpu['available_vram_gb']}/{gpu['vram_gb']} GB VRAM)"
    elif gpu["mps_available"]:
        recommended_precision = "fp16"
        device_label = f"Apple GPU ({total_ram_gb} GB Unified RAM)"
    else:
        recommended_precision = "fp32"
        gpu_note = f" · {gpu['gpu_name']} (Integrated)" if gpu["gpu_is_integrated"] and gpu["gpu_name"] else ""
        device_label = f"CPU ({cpu['cpu_model'][:38]}, {avail_ram_gb}/{total_ram_gb} GB RAM avail{gpu_note})"

    # Preserve legacy readiness metrics for caller profile
    runtime_ok = bool(has_torch and has_transformers)
    hardware_sufficient_for_9b = bool(
        (gpu["cuda_available"] and gpu["vram_gb"] >= 8.0) or total_ram_gb >= 16.0
    )
    ready = bool(weights_ok and runtime_ok and hardware_sufficient_for_9b)

    issues: list[str] = []
    if not has_transformers or not has_torch:
        issues.append("PyTorch / Transformers runtime ('torch', 'transformers', 'accelerate', 'safetensors') is not installed.")
    if not weights_ok:
        issues.append(
            f"Weights for profile '{profile_id}' not found at '{w_dir}'. Run download_garrf_anna_model.py with --approve-download."
        )
    if not hardware_sufficient_for_9b and profile_id == "garrf-anna-9b":
        issues.append(
            f"System RAM ({total_ram_gb} GB total, {avail_ram_gb} GB free) without a dedicated CUDA GPU is insufficient for Qwen3.5-9B; choose a lighter Anna GARRF profile or Online API mode."
        )

    result: dict[str, Any] = {
        "product_name": "Anna GARRF AI",
        "model_profile": LOCAL_MODEL_PROFILES.get(profile_id, LOCAL_MODEL_PROFILES["garrf-anna-9b"]).model_profile_name,
        "base_model_id": LOCAL_MODEL_PROFILES.get(profile_id, LOCAL_MODEL_PROFILES["garrf-anna-9b"]).base_model_id,
        "os": f"{platform.system()} {platform.release()}",
        **cpu,
        "system_ram_gb": total_ram_gb,
        "available_ram_gb": avail_ram_gb,
        "disk_free_gb": disk_free_gb,
        **gpu,
        "device_label": device_label,
        "recommended_precision": recommended_precision,
        "supported_precisions": supported_precisions,
        "supported_quantizations": supported_quantizations,
        "runtime_packages": {
            "torch": has_torch,
            "transformers": has_transformers,
            "accelerate": has_accelerate,
            "bitsandbytes": has_bitsandbytes,
            "safetensors": has_safetensors,
        },
        "weights_dir": str(w_dir),
        "weights_present": weights_ok,
        "missing_files": missing_files,
        "installed_profiles": installed_profiles,
        "hardware_sufficient": hardware_sufficient_for_9b,
        "ready": ready,
        "issues": issues,
    }
    result["hardware_fingerprint"] = compute_hardware_fingerprint(result)
    return result
