"""Integration tests for ACHARYA unified upgrades on top of e8dad8f (greeting guard, lecture library, custom instructions, no secrets)."""
from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from backend.main import app
from backend.schemas.ai import ProviderConnectionConfig
from backend.schemas.lessons import LessonPlan, TeachingSlide
from backend.teaching.lesson_planner import strip_repetitive_greetings
from backend.teaching.lesson_store import LessonStore


client = TestClient(app)


def test_repetitive_greeting_guard_preserves_opening_and_quotes():
    assert strip_repetitive_greetings(
        "Welcome back everyone! Today we examine strain.", is_opening_slide=True
    ).startswith("Welcome back")
    cleaned = strip_repetitive_greetings(
        "Welcome back everyone! Now notice how stiffness governs resonance.", is_opening_slide=False
    )
    assert "welcome back" not in cleaned.lower()
    assert cleaned.startswith("Now notice how stiffness")

    cleaned2 = strip_repetitive_greetings(
        "Hello students, I am Prof. Anna. Let us inspect Equation 1.", is_opening_slide=False
    )
    assert "hello students" not in cleaned2.lower()
    assert "i am prof. anna" not in cleaned2.lower()

    quoted = '"Welcome back to the laboratory," the author wrote in Chapter 1.'
    assert strip_repetitive_greetings(quoted, is_opening_slide=False) == quoted


def test_persistent_lecture_library_api_and_no_secrets():
    fixture_pdf = Path("tests/fixtures/help_shm.pdf")
    assert fixture_pdf.exists()

    up = client.post(
        "/api/documents/upload",
        data={"session_id": "lib-unified-sess"},
        files={"file": ("help_shm.pdf", fixture_pdf.read_bytes(), "application/pdf")},
    )
    assert up.status_code == 200
    doc_id = up.json()["document"]["doc_id"]

    gen_res = client.post(
        "/api/lessons/generate",
        json={
            "session_id": "lib-unified-sess",
            "doc_id": doc_id,
            "audience_level": "ug",
            "custom_instructions": "Explain difficult words in simple English with Indian bridge examples.",
            "target_slide_count": 6,
            "allow_deterministic_fallback": True,
        },
    )
    assert gen_res.status_code == 200
    lesson = gen_res.json()
    lid = lesson["lesson_id"]

    # No slide 2..N should start with repetitive greetings
    for sl in lesson["slides"][1:]:
        for seg in sl["narration_segments"]:
            low = seg["spoken_text"].strip().lower()
            assert not low.startswith("welcome back")
            assert not low.startswith("hello everyone")

    # Reload-safe prepare-narration works even with a brand-new session_id
    prep = client.post(
        "/api/teaching/prepare-narration",
        json={"session_id": "brand-new-reloaded-session", "lesson_id": lid, "speed": 1.0},
    )
    assert prep.status_code == 200
    assert len(prep.json()["slides"]) == len(lesson["slides"])

    # Persistent lecture catalog CRUD
    lst = client.get("/api/lectures")
    assert lst.status_code == 200
    assert any(x["lesson_id"] == lid for x in lst.json()["lectures"])

    patched = client.patch(
        f"/api/lectures/{lid}",
        json={"lesson_title": "SHM Renamed Lecture", "custom_instructions": "Add worked examples."},
    )
    assert patched.status_code == 200
    assert patched.json()["lesson_title"] == "SHM Renamed Lecture"

    fetched = client.get(f"/api/lectures/{lid}")
    assert fetched.status_code == 200
    raw_json = json.dumps(fetched.json()).lower()
    assert "api_key" not in raw_json

    assert client.delete(f"/api/lectures/{lid}").status_code == 200
    assert client.get(f"/api/lectures/{lid}").status_code == 404
    client.delete("/api/sessions/lib-unified-sess")


def test_lesson_store_disk_persistence_across_restart(tmp_path: Path):
    store1 = LessonStore(persist_dir=tmp_path)
    lp = LessonPlan(
        lesson_id="persist_unified_01",
        session_id="s1",
        source_doc_id="d1",
        source_filename="notes.pdf",
        workflow="pdf_to_ppt",
        lesson_title="Saved Across Restart",
        slides=[TeachingSlide(slide_id="s1", slide_number=1, title="Intro", visible_bullets=["Point A"])],
    )
    store1.save(lp)
    assert (tmp_path / "persist_unified_01.json").exists()

    store2 = LessonStore(persist_dir=tmp_path)
    reloaded = store2.get_by_id("persist_unified_01")
    assert reloaded is not None
    assert reloaded.lesson_title == "Saved Across Restart"
    assert reloaded.slides[0].visible_bullets == ["Point A"]


def test_custom_instructions_passed_to_ai_and_greetings_stripped():
    captured_prompts: list[str] = []

    async def mock_structured(messages, schema=None, **kwargs):
        captured_prompts.append(" ".join(m.content for m in messages))
        if "slide_plan" in json.dumps(schema or {}):
            return {
                "lesson_title": "AI Vibrations Course",
                "learning_objectives": ["Understand resonance"],
                "slide_plan": [
                    {"title": "Harmonic Motion", "layout_type": "concept_intro", "source_pages": [1]},
                ],
            }, {}
        return {
            "title": "Harmonic Motion",
            "visible_bullets": ["Oscillation exchanges kinetic and potential energy"],
            "narration_segments": [
                {"spoken_text": "Welcome back everyone! Think of a railway spring bouncing gently.", "pose": "explain"}
            ],
        }, {}

    fake_provider = AsyncMock()
    fake_provider.config = ProviderConnectionConfig(
        mode="online_api",
        provider="gemini",
        model="gemini-2.5-flash",
        api_key="test-secret-never-saved",
        explicit_online_consent=True,
    )
    fake_provider.generate_structured_output = AsyncMock(side_effect=mock_structured)

    up = client.post(
        "/api/documents/upload",
        data={"session_id": "ai-unified-sess"},
        files={"file": ("vib.txt", b"Natural frequency omega_n = sqrt(k/m). Resonance amplifies amplitude.", "text/plain")},
    )
    doc_id = up.json()["document"]["doc_id"]

    with patch("backend.teaching.lesson_planner.create_provider", return_value=fake_provider):
        res = client.post(
            "/api/lessons/generate",
            json={
                "session_id": "ai-unified-sess",
                "doc_id": doc_id,
                "custom_instructions": "Use railway coach analogies.",
                "config": {
                    "mode": "online_api",
                    "provider": "gemini",
                    "model": "gemini-2.5-flash",
                    "api_key": "test-secret-never-saved",
                    "explicit_online_consent": True,
                },
            },
        )
    assert res.status_code == 200
    lesson = res.json()
    assert any("Use railway coach analogies." in p for p in captured_prompts)
    assert not lesson["slides"][1]["narration_segments"][0]["spoken_text"].lower().startswith("welcome back")
    assert "test-secret-never-saved" not in json.dumps(lesson)
    client.delete(f"/api/lectures/{lesson['lesson_id']}")
    client.delete("/api/sessions/ai-unified-sess")
