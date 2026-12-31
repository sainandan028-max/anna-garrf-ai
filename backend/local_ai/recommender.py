"""Hardware-adaptive local model recommendation engine with OS/browser headroom reservation."""

from __future__ import annotations

from typing import Any, Optional

from .model_config import LOCAL_MODEL_PROFILES, LocalModelProfile, OptimizationPreference


# Quality-ordered from highest to lightest for balanced/quality selection
_QUALITY_ORDER = [
    "anna-garrf-institutional",
    "anna-garrf-professional",
    "garrf-anna-9b",
    "anna-garrf-standard",
    "anna-garrf-lite",
    "anna-garrf-nano",
]
_FAST_ORDER = list(reversed(_QUALITY_ORDER))


def _effective_cpu_budget_gb(hw: dict[str, Any]) -> tuple[float, float]:
    """Reserve OS + Browser + Document + Audio headroom before budgeting LLM RAM."""
    total_ram = float(hw.get("system_ram_gb", 0.0) or 0.0)
    avail_ram = float(hw.get("available_ram_gb", total_ram) or total_ram)
    reserved = max(3.5, round(total_ram * 0.28, 2))
    safe_from_total = max(0.0, round(total_ram - reserved, 2))
    # Leave at least 1.5 GB headroom on currently free RAM so running apps stay responsive
    safe_from_avail = max(0.0, round(avail_ram - 1.5, 2))
    return safe_from_total, max(safe_from_total * 0.75, safe_from_avail)


def _evaluate_profile(
    prof: LocalModelProfile,
    hw: dict[str, Any],
    installed_map: dict[str, Any],
    benchmarks: dict[str, Any],
) -> dict[str, Any]:
    total_ram = float(hw.get("system_ram_gb", 0.0) or 0.0)
    avail_ram = float(hw.get("available_ram_gb", total_ram) or total_ram)
    cuda_ok = bool(hw.get("cuda_available"))
    mps_ok = bool(hw.get("mps_available"))
    vram_total = float(hw.get("vram_gb", 0.0) or 0.0)
    vram_avail = float(hw.get("available_vram_gb", vram_total) or vram_total)
    has_bnb = bool((hw.get("runtime_packages") or {}).get("bitsandbytes"))
    bf16_ok = bool(hw.get("bf16_supported"))
    disk_free = float(hw.get("disk_free_gb", 0.0) or 0.0)

    inst_info = installed_map.get(prof.profile_id, {})
    is_installed = bool(inst_info.get("installed", False))

    bench = benchmarks.get(prof.profile_id)
    measured_oom = bool(bench and bench.get("oom_failed"))
    measured_tps = float(bench.get("tokens_per_second", 0.0) or 0.0) if bench else 0.0

    fits = False
    exec_device = "cpu"
    precision = "unsuitable"
    mem_needed = prof.min_ram_cpu_gb
    reason = ""

    if measured_oom:
        fits = False
        reason = "Previous local run exhausted available memory for this profile."
    elif cuda_ok and not hw.get("gpu_is_integrated"):
        usable_vram = max(vram_avail, vram_total - 1.2)
        if usable_vram >= prof.min_vram_fp16_gb:
            fits = True
            exec_device = "cuda"
            precision = "bf16" if bf16_ok else "fp16"
            mem_needed = prof.min_vram_fp16_gb
            reason = f"Fits GPU VRAM in {precision.upper()} ({vram_total:.1f} GB VRAM)."
        elif has_bnb and usable_vram >= prof.min_vram_4bit_gb:
            fits = True
            exec_device = "cuda"
            precision = "4bit_nf4"
            mem_needed = prof.min_vram_4bit_gb
            reason = f"Fits GPU VRAM with 4-bit NF4 quantization ({vram_total:.1f} GB VRAM)."
        else:
            # Check CPU / RAM fallback for smaller models if CUDA VRAM is small (e.g. 4-6 GB)
            safe_total, _ = _effective_cpu_budget_gb(hw)
            if total_ram >= prof.min_ram_cpu_gb and safe_total >= prof.parameter_count_b * 1.4:
                fits = True
                exec_device = "cpu"
                precision = "fp32"
                reason = f"VRAM ({vram_total:.1f} GB) too small for GPU, usable on CPU ({total_ram:.1f} GB RAM)."
            else:
                fits = False
                reason = f"Requires >= {prof.min_vram_4bit_gb if has_bnb else prof.min_vram_fp16_gb:.1f} GB VRAM (detected {vram_total:.1f} GB)."
    elif mps_ok:
        if total_ram >= prof.min_ram_cpu_gb * 0.9:
            fits = True
            exec_device = "mps"
            precision = "fp16"
            reason = f"Fits Apple Unified Memory ({total_ram:.1f} GB)."
        else:
            fits = False
            reason = f"Requires >= {prof.min_ram_cpu_gb:.0f} GB Unified Memory."
    else:
        # CPU-only path (never assume integrated GPU provides usable VRAM)
        safe_total, safe_avail = _effective_cpu_budget_gb(hw)
        # Estimate FP32 / quantized RAM needed with context cache overhead
        est_cpu_need = max(prof.min_ram_cpu_gb * 0.65, prof.parameter_count_b * 1.75)
        mem_needed = round(est_cpu_need, 1)
        if total_ram >= prof.min_ram_cpu_gb and safe_total >= est_cpu_need * 0.72 and safe_avail >= 2.0:
            fits = True
            exec_device = "cpu"
            precision = "fp32"
            reason = (
                f"Fits CPU RAM ({avail_ram:.1f}/{total_ram:.1f} GB RAM; reserves OS/browser headroom)."
                if not prof.prompt_compact_mode
                else f"Compact CPU-friendly profile ({avail_ram:.1f}/{total_ram:.1f} GB RAM)."
            )
        else:
            fits = False
            reason = (
                f"Needs >= {prof.min_ram_cpu_gb:.0f} GB system RAM on CPU "
                f"(detected {total_ram:.1f} GB total, {avail_ram:.1f} GB available)."
            )

    disk_ok = is_installed or disk_free <= 0.0 or disk_free >= prof.estimated_disk_gb
    return {
        "profile_id": prof.profile_id,
        "display_name": prof.model_profile_name,
        "tier_label": prof.tier_label,
        "base_model_id": prof.base_model_id,
        "hf_repo_url": prof.hf_repo_url,
        "parameter_count_b": prof.parameter_count_b,
        "estimated_disk_gb": prof.estimated_disk_gb,
        "estimated_memory_needed_gb": mem_needed,
        "fits_hardware": fits,
        "disk_sufficient": disk_ok,
        "execution_device": exec_device,
        "recommended_precision": precision,
        "installed": is_installed,
        "requires_download": not is_installed,
        "supports_vision": prof.supports_vision,
        "supports_structured_json": prof.supports_structured_json,
        "measured_tps": measured_tps if measured_tps > 0 else None,
        "reason": reason,
    }


def recommend_models(
    hw: dict[str, Any],
    preference: OptimizationPreference = "balanced",
    benchmarks: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Evaluate all Qwen3.5 profiles against real or mocked hardware and select optimal fit."""
    installed_map = hw.get("installed_profiles") or {}
    bench_map = benchmarks or {}
    evaluations: list[dict[str, Any]] = []

    for pid in _FAST_ORDER:
        prof = LOCAL_MODEL_PROFILES[pid]
        evaluations.append(_evaluate_profile(prof, hw, installed_map, bench_map))

    by_id = {e["profile_id"]: e for e in evaluations}
    fitting = [e for e in evaluations if e["fits_hardware"]]

    recommended_id: Optional[str] = None
    if fitting:
        if preference == "fastest":
            # Prefer smallest installed fitting model, otherwise smallest fitting model
            installed_fit = [e for e in fitting if e["installed"]]
            recommended_id = (installed_fit[0] if installed_fit else fitting[0])["profile_id"]
        elif preference == "highest_quality":
            # Largest model that safely fits; downgrade if measured benchmark < 1.5 tok/s on CPU
            for pid in _QUALITY_ORDER:
                ev = by_id[pid]
                if ev["fits_hardware"] and (ev["measured_tps"] is None or ev["measured_tps"] >= 1.5):
                    recommended_id = pid
                    break
            if not recommended_id:
                recommended_id = fitting[-1]["profile_id"]
        else:
            # Balanced: avoid 27B/35B unless GPU >= 16 GB VRAM or >= 48 GB RAM; prefer sweet spot per tier
            for pid in _QUALITY_ORDER:
                ev = by_id[pid]
                if not ev["fits_hardware"]:
                    continue
                # On CPU-only hosts, cap balanced default at 4B unless >= 28 GB RAM
                if ev["execution_device"] == "cpu" and ev["parameter_count_b"] >= 9.0 and float(hw.get("system_ram_gb", 0)) < 28.0:
                    continue
                if ev["measured_tps"] is not None and ev["measured_tps"] < 2.0 and pid != "anna-garrf-nano":
                    continue
                recommended_id = pid
                break
            if not recommended_id:
                recommended_id = fitting[0]["profile_id"]

    for ev in evaluations:
        if ev["profile_id"] == recommended_id:
            ev["recommended"] = True
            ev["status_badge"] = "recommended_installed" if ev["installed"] else "recommended_download"
        elif not ev["fits_hardware"]:
            ev["recommended"] = False
            ev["status_badge"] = "unsuitable"
        elif ev["installed"]:
            ev["recommended"] = False
            ev["status_badge"] = "installed"
        else:
            ev["recommended"] = False
            ev["status_badge"] = "download_required"

    if recommended_id:
        rec = by_id[recommended_id]
        summary = (
            f"Recommended: {rec['display_name']} ({rec['base_model_id']}) on {rec['execution_device'].upper()} "
            f"[{rec['recommended_precision']}]. {rec['reason']}"
        )
        if rec["requires_download"]:
            summary += f" Requires ~{rec['estimated_disk_gb']} GB local storage download (explicit approval required)."
    else:
        summary = (
            "Local hardware does not meet minimum memory headroom for offline Qwen3.5 checkpoints. "
            "Use Online API mode cleanly."
        )

    return {
        "preference": preference,
        "recommended_profile_id": recommended_id,
        "recommended_profile": by_id.get(recommended_id) if recommended_id else None,
        "any_installed": any(e["installed"] for e in evaluations),
        "any_fits_hardware": len(fitting) > 0,
        "recommendation_summary": summary,
        "profiles": evaluations,
    }
