"""Milestone 8 tests: Hardware-adaptive recommendations, OOM downgrades, Render guards, lecture caching & slide variants."""
from __future__ import annotations

import os
from fastapi.testclient import TestClient

from backend.config import settings
from backend.local_ai.model_config import LOCAL_MODEL_PROFILES
from backend.local_ai.recommender import recommend_models
from backend.main import app
from backend.providers.base import AIProvider
from backend.schemas.ai import (
    ChatMessage,
    ModelCapabilities,
    ModelInfo,
    ProviderConnectionConfig,
    ProviderType,
)
from backend.schemas.lessons import LessonGenerateRequest
from backend.teaching.lesson_planner import generate_lesson_plan
from backend.documents.extractor import extract_document


client = TestClient(app)


def _mock_hw(
    ram_total: float,
    ram_avail: float | None = None,
    cuda: bool = False,
    vram_total: float = 0.0,
    vram_avail: float = 0.0,
    integrated: bool = False,
    bnb: bool = False,
    bf16: bool = False,
    installed: list[str] | None = None,
) -> dict:
    inst_set = set(installed or [])
    return {
        "system_ram_gb": ram_total,
        "available_ram_gb": ram_avail if ram_avail is not None else round(ram_total * 0.72, 2),
        "cuda_available": cuda,
        "mps_available": False,
        "vram_gb": vram_total,
        "available_vram_gb": vram_avail or vram_total,
        "gpu_is_integrated": integrated,
        "bf16_supported": bf16,
        "disk_free_gb": 120.0,
        "runtime_packages": {"bitsandbytes": bnb, "torch": True, "transformers": True},
        "installed_profiles": {pid: {"installed": pid in inst_set} for pid in LOCAL_MODEL_PROFILES},
    }


def test_hardware_recommendation_profiles_matrix():
    # 1. Low-memory 8 GB CPU + integrated Intel GPU must NEVER recommend 9B or count iGPU VRAM
    hw_8gb = _mock_hw(8.0, ram_avail=5.8, cuda=False, vram_total=0.0, integrated=True)
    rec_8 = recommend_models(hw_8gb, preference="balanced")
    assert rec_8["recommended_profile_id"] in ("anna-garrf-lite", "anna-garrf-nano")
    assert rec_8["recommended_profile_id"] != "garrf-anna-9b"
    assert next(p for p in rec_8["profiles"] if p["profile_id"] == "garrf-anna-9b")["fits_hardware"] is False

    # 2. 16 GB CPU laptop recommends 4B Standard, not 9B
    hw_16gb = _mock_hw(16.0, ram_avail=12.0, cuda=False)
    rec_16 = recommend_models(hw_16gb, preference="balanced")
    assert rec_16["recommended_profile_id"] == "anna-garrf-standard"

    # 3. 32 GB CPU workstation can fit 9B when highest_quality selected
    hw_32gb = _mock_hw(32.0, ram_avail=26.0, cuda=False)
    rec_32 = recommend_models(hw_32gb, preference="highest_quality")
    assert rec_32["recommended_profile_id"] == "garrf-anna-9b"

    # 4. 8 GB CUDA VRAM with bitsandbytes fits 9B 4-bit
    hw_gpu8 = _mock_hw(16.0, cuda=True, vram_total=8.0, vram_avail=7.6, bnb=True)
    rec_gpu8 = recommend_models(hw_gpu8, preference="balanced")
    assert rec_gpu8["recommended_profile_id"] == "garrf-anna-9b"
    assert rec_gpu8["recommended_profile"]["execution_device"] == "cuda"
    assert rec_gpu8["recommended_profile"]["recommended_precision"] == "4bit_nf4"

    # 5. 24 GB CUDA VRAM with bitsandbytes + bf16 fits 27B / 35B institutional tiers
    hw_gpu24 = _mock_hw(64.0, cuda=True, vram_total=24.0, vram_avail=23.2, bnb=True, bf16=True)
    rec_gpu24 = recommend_models(hw_gpu24, preference="highest_quality")
    assert rec_gpu24["recommended_profile_id"] in ("anna-garrf-professional", "anna-garrf-institutional")

    # 6. Extremely low RAM (< 4 GB) rejects all local checkpoints cleanly
    hw_tiny = _mock_hw(3.5, ram_avail=1.2)
    rec_tiny = recommend_models(hw_tiny)
    assert rec_tiny["any_fits_hardware"] is False
    assert rec_tiny["recommended_profile_id"] is None

    # 7. Benchmark OOM downgrades recommendation safely
    rec_oom = recommend_models(hw_gpu8, preference="balanced", benchmarks={"garrf-anna-9b": {"oom_failed": True}})
    assert rec_oom["recommended_profile_id"] == "anna-garrf-standard"


def test_recommendation_and_hosted_benchmark_guard_endpoints():
    r = client.get("/api/garrf-anna/recommend?preference=fastest")
    assert r.status_code == 200
    body = r.json()
    assert "hardware" in body
    assert len(body["profiles"]) >= 6

    orig_profile = settings.deployment_profile
    try:
        settings.deployment_profile = "cloud_hosted"
        b = client.post("/api/garrf-anna/benchmark", json={"profile_id": "auto"})
        assert b.status_code == 400
    finally:
        settings.deployment_profile = orig_profile


class _CountingMockProvider(AIProvider):
    def __init__(self) -> None:
        super().__init__(
            ProviderConnectionConfig(
                mode="online_api",
                provider="gemini",
                model="mock-gemini",
                explicit_online_consent=True,
                api_key="test-key-never-stored",  # type: ignore[arg-type]
            )
        )
        self.calls = 0

    def get_capabilities(self, model_name=None):
        return ModelCapabilities(text=True, vision=False, structured_json=True)

    async def list_models(self):
        return [ModelInfo(id="mock-gemini", name="Mock", capabilities=self.get_capabilities())]

    async def check_connection(self):
        raise NotImplementedError

    async def generate_text(self, messages: list[ChatMessage], request_id=None):
        self.calls += 1
        return ('{"lesson_title":"Mock Lecture","learning_objectives":["Obj 1"],"prerequisites":[],"slide_plan":[{"title":"Core Law","layout_type":"concept_intro","source_pages":[1],"learning_objective":"Understand core law"}],"visible_bullets":["Hooke law F = -k x"],"equations":["F = -k x"],"diagram_nodes":["Force","Displacement"],"practical_example":"Coil spring","understanding_question":"What is k?","transition_text":"Next.","narration_segments":[{"spoken_text":"Let us examine Hooke law visually.","pose":"explain"}]}', {})

    async def generate_embedding(self, texts):
        return []

    async def stream_response(self, messages: list[ChatMessage], request_id=None):
        text, _ = await self.generate_text(messages, request_id)
        yield text


import asyncio


def test_lecture_package_cache_strategies_and_slide_variants():
    doc = extract_document(b"Beam vibration and Hooke's law F = -k * x governs elastic restoring forces.", "notes.txt")
    mock = _CountingMockProvider()
    req = LessonGenerateRequest(
        session_id="sess-cache-1",
        doc_id=doc.doc_id,
        preparation_strategy="fully_prepared",
        config=mock.config,
    )

    plan1 = asyncio.run(generate_lesson_plan(doc, req, provider_override=mock))
    assert plan1.preparation_strategy == "fully_prepared"
    assert plan1.doc_checksum == doc.checksum
    assert plan1.prepared_slides_count == len(plan1.slides)
    assert plan1.cache_hit is False
    calls_after_first = mock.calls
    assert calls_after_first >= 1

    # Second identical generation hits lecture cache with ZERO additional LLM calls!
    plan2 = asyncio.run(generate_lesson_plan(doc, req, provider_override=mock))
    assert plan2.cache_hit is True
    assert plan2.lesson_id == plan1.lesson_id
    assert mock.calls == calls_after_first

    # Changing theme or session invalidates / isolates cache cleanly
    req_diff_theme = req.model_copy(update={"theme": "dark_classroom"})
    plan3 = asyncio.run(generate_lesson_plan(doc, req_diff_theme, provider_override=mock))
    assert plan3.cache_hit is False
    assert mock.calls > calls_after_first

    req_other_sess = req.model_copy(update={"session_id": "sess-cache-other"})
    plan4 = asyncio.run(generate_lesson_plan(doc, req_other_sess, provider_override=mock))
    assert plan4.cache_hit is False

    # Upload via FastAPI and verify /api/lessons/explain-slide preserves original slide & caches variants
    up = client.post(
        "/api/documents/upload",
        data={"session_id": "sess-var-1"},
        files={"file": ("hooke.txt", b"Hooke law F = -k x applies in linear elastic solids.", "text/plain")},
    )
    assert up.status_code == 200
    doc_id = up.json()["document"]["doc_id"]

    gen = client.post(
        "/api/lessons/generate",
        json={
            "session_id": "sess-var-1",
            "doc_id": doc_id,
            "preparation_strategy": "fully_prepared",
            "allow_deterministic_fallback": True,
        },
    )
    assert gen.status_code == 200
    lesson_data = gen.json()
    orig_narration = lesson_data["slides"][1]["teacher_narration"]

    s_req = {
        "session_id": "sess-var-1",
        "lesson_id": lesson_data["lesson_id"],
        "slide_id": lesson_data["slides"][1]["slide_id"],
        "variant": "simpler",
    }
    ex1 = client.post("/api/lessons/explain-slide", json=s_req)
    assert ex1.status_code == 200
    assert ex1.json()["cached"] is False
    assert len(ex1.json()["explanation"]) > 10

    ex2 = client.post("/api/lessons/explain-slide", json=s_req)
    assert ex2.status_code == 200
    assert ex2.json()["cached"] is True

    # Verify original prepared slide narration remained intact
    check_lesson = client.get(f"/api/lessons/sess-var-1/{lesson_data['lesson_id']}").json()
    assert check_lesson["slides"][1]["teacher_narration"] == orig_narration
