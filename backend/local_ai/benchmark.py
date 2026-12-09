"""Lightweight cached local inference benchmark for model recommendations."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

from .model_config import DEFAULT_MODELS_DIR


BENCHMARK_CACHE_PATH = DEFAULT_MODELS_DIR / ".benchmark_cache.json"
_BENCH_LOCK = threading.Lock()


def _load_cache() -> dict[str, Any]:
    try:
        if BENCHMARK_CACHE_PATH.exists():
            return json.loads(BENCHMARK_CACHE_PATH.read_text(encoding="utf-8"))
    except Exception:
        pass
    return {}


def _save_cache(data: dict[str, Any]) -> None:
    try:
        BENCHMARK_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        BENCHMARK_CACHE_PATH.write_text(json.dumps(data, indent=2), encoding="utf-8")
    except Exception:
        pass


def get_cached_benchmarks(hardware_fingerprint: str) -> dict[str, Any]:
    with _BENCH_LOCK:
        cache = _load_cache()
        return dict(cache.get(hardware_fingerprint, {}))


def record_benchmark_result(hardware_fingerprint: str, profile_id: str, metrics: dict[str, Any]) -> None:
    with _BENCH_LOCK:
        cache = _load_cache()
        hw_entry = cache.setdefault(hardware_fingerprint, {})
        hw_entry[profile_id] = {
            **metrics,
            "recorded_at_epoch": int(time.time()),
        }
        _save_cache(cache)


def mark_profile_oom(hardware_fingerprint: str, profile_id: str, reason: str) -> None:
    record_benchmark_result(
        hardware_fingerprint,
        profile_id,
        {
            "oom_failed": True,
            "error": reason,
            "tokens_per_second": 0.0,
        },
    )


def run_lightweight_benchmark(model_mgr: Any, profile_id: str = "auto", weights_path: str = "") -> dict[str, Any]:
    """Run a representative short teaching prompt on an installed profile to measure real throughput."""
    from .hardware_detection import detect_hardware_and_runtime
    from .recommender import recommend_models
    from ..schemas.ai import ChatMessage

    hw = detect_hardware_and_runtime(weights_path=weights_path)
    fp = hw["hardware_fingerprint"]
    resolved_pid = profile_id
    if resolved_pid in ("", "auto"):
        rec = recommend_models(hw, "balanced", get_cached_benchmarks(fp))
        resolved_pid = rec.get("recommended_profile_id") or "garrf-anna-9b"

    inst = (hw.get("installed_profiles") or {}).get(resolved_pid, {})
    if not inst.get("installed") and not weights_path:
        return {
            "ok": False,
            "profile_id": resolved_pid,
            "message": f"Profile '{resolved_pid}' weights are not installed locally yet.",
        }

    t_load0 = time.perf_counter()
    model_mgr.load_model(profile_id=resolved_pid, weights_path=weights_path)
    load_s = round(time.perf_counter() - t_load0, 2)

    from .inference_engine import generate_local_response

    prompt = [
        ChatMessage(
            role="user",
            content='Reply with JSON only: {"concept":"Hooke Law","summary":"Stress is proportional to strain within elastic limit."}',
        )
    ]
    t_gen0 = time.perf_counter()
    text, usage = generate_local_response(prompt, max_tokens=64, temperature=0.1, profile_id=resolved_pid, weights_path=weights_path)
    gen_s = max(0.01, time.perf_counter() - t_gen0)
    comp_tokens = int(usage.get("completion_tokens", max(1, len(text.split()))))
    tps = round(comp_tokens / gen_s, 2)

    structured_ok = False
    try:
        from ..providers.base import extract_json_object

        parsed = extract_json_object(text)
        structured_ok = isinstance(parsed, dict) and bool(parsed)
    except Exception:
        structured_ok = False

    metrics = {
        "ok": True,
        "profile_id": resolved_pid,
        "load_time_seconds": load_s,
        "generation_seconds": round(gen_s, 2),
        "completion_tokens": comp_tokens,
        "tokens_per_second": tps,
        "structured_json_valid": structured_ok,
        "oom_failed": False,
    }
    record_benchmark_result(fp, resolved_pid, metrics)
    return metrics
