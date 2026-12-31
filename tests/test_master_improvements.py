"""Regression & feature tests for ACHARYA Master Engineering Improvements."""
from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from backend.main import app
from backend.schemas.ai import ProviderConnectionConfig
from backend.schemas.documents import DocumentIR, DocumentPageOrSlide
from backend.schemas.lessons import (
    LessonGenerateRequest,
    NarrationSegment,
    TeachingSlide,
    VisualElement,
)
from backend.teaching.lesson_planner import (
    _distribute_pages_across_slots,
    _resolve_semantic_target,
    strip_repetitive_greetings,
)
from backend.teaching.lesson_store import LessonStore


client = TestClient(app)


def test_repetitive_greeting_guard_preserves_opening_and_quotes():
    assert strip_repetitive_greetings("Welcome back everyone! Today we examine strain.", is_opening_slide=True).startswith("Welcome back")
    cleaned = strip_repetitive_greetings("Welcome back everyone! Now notice how stiffness governs resonance.", is_opening_slide=False)
    assert "welcome back" not in cleaned.lower()
    assert cleaned.startswith("Now notice how stiffness")

    cleaned2 = strip_repetitive_greetings("Hello students, I am Prof. Anna. Let us inspect Equation 1.", is_opening_slide=False)
    assert "hello students" not in cleaned2.lower()
    assert "i am prof. anna" not in cleaned2.lower()

    quoted = '"Welcome back to the laboratory," the author wrote in Chapter 1.'
    assert strip_repetitive_greetings(quoted, is_opening_slide=False) == quoted


def test_semantic_pointer_target_resolution_and_none_surface():
    sl = TeachingSlide(
        slide_id="sl_02",
        slide_number=2,
        title="Stress-Strain Equation",
        visual_elements=[
            VisualElement(element_id="sl_02_heading", kind="heading", content="Stress-Strain Equation"),
            VisualElement(element_id="sl_02_b1", kind="bullet", content="Elastic deformation is reversible"),
            VisualElement(element_id="sl_02_eq1", kind="equation", title="Hooke's Law", content="sigma = E * epsilon"),
            VisualElement(element_id="sl_02_img1", kind="image", title="Stress Curve", content="Source figure"),
        ],
    )
    # Explicit target_kind = equation -> points to equation card (NOT sequential index)
    tid, surf, kind, reveal = _resolve_semantic_target(
        NarrationSegment(segment_id="s1", spoken_text="Look at this law.", target_kind="equation", target_index=1),
        sl,
        seg_idx=1,
    )
    assert tid == "sl_02_eq1" and surf == "board" and kind == "equation" and reveal == "equation"

    # Explicit target_kind = image -> points to left "slide" surface
    tid2, surf2, kind2, _ = _resolve_semantic_target(
        NarrationSegment(segment_id="s2", spoken_text="Check the curve.", target_kind="image", target_index=1),
        sl,
        seg_idx=2,
    )
    assert tid2 == "sl_02_img1" and surf2 == "slide" and kind2 == "image"

    # Explicit none -> no pointer target
    tid3, surf3, kind3, _ = _resolve_semantic_target(
        NarrationSegment(segment_id="s3", spoken_text="Pause and think intuitively.", target_kind="none", surface="none"),
        sl,
        seg_idx=3,
    )
    assert tid3 is None and surf3 == "none" and kind3 == "none"

    # Keyword fallback matches equation when model omits target_kind
    tid4, _, kind4, _ = _resolve_semantic_target(
        NarrationSegment(segment_id="s4", spoken_text="In this mathematical formula we relate stress to strain."),
        sl,
        seg_idx=4,
    )
    assert tid4 == "sl_02_eq1" and kind4 == "equation"


def test_full_pdf_page_coverage_no_dropped_tail_pages():
    pages = [
        DocumentPageOrSlide(number=i, kind="pdf_page", title=f"Topic {i}", text=f"Content for page {i}.")
        for i in range(1, 11)
    ]
    groups = _distribute_pages_across_slots(pages, 4)
    covered = sorted(p.number for grp in groups for p in grp)
    assert covered == list(range(1, 11))


def test_persistent_lecture_library_api_custom_instructions_and_no_secrets(tmp_path: Path):
    fixture_pdf = Path("tests/fixtures/help_shm.pdf")
    assert fixture_pdf.exists()

    up = client.post(
        "/api/documents/upload",
        data={"session_id": "lib-test-sess"},
        files={"file": ("help_shm.pdf", fixture_pdf.read_bytes(), "application/pdf")},
    )
    assert up.status_code == 200
    doc = up.json()["document"]
    assert len(doc.get("content_checksum", "")) == 64

    # Preview outline works before full preparation
    out_res = client.post(
        "/api/lessons/outline",
        json={
            "session_id": "lib-test-sess",
            "doc_id": doc["doc_id"],
            "lecture_title": "SHM Essentials",
            "target_slide_count": 6,
            "allow_deterministic_fallback": True,
        },
    )
    assert out_res.status_code == 200
    outline = out_res.json()
    assert outline["generation_mode"] == "structured_fallback"
    assert len(outline["slide_plan"]) >= 4

    # Generate lesson with custom instructions (deterministic draft without AI must honestly say structured_fallback)
    gen_res = client.post(
        "/api/lessons/generate",
        json={
            "session_id": "lib-test-sess",
            "doc_id": doc["doc_id"],
            "lecture_title": "SHM Master Lecture",
            "audience_level": "ug",
            "custom_instructions": "Explain difficult words in simple English with Indian bridge examples.",
            "target_slide_count": 6,
            "allow_deterministic_fallback": True,
        },
    )
    assert gen_res.status_code == 200
    lesson = gen_res.json()
    lid = lesson["lesson_id"]
    assert lesson["generation_mode"] == "structured_fallback"
    assert lesson["source_filename"] == "help_shm.pdf"
    assert lesson["source_checksum"] == doc["content_checksum"]
    assert "Indian bridge examples" in lesson["custom_instructions"]
    assert lesson["estimated_duration_seconds"] >= 10

    # No slide 2..N should begin with repetitive greetings
    for sl in lesson["slides"][1:]:
        for seg in sl["narration_segments"]:
            low = seg["spoken_text"].strip().lower()
            assert not low.startswith("welcome back")
            assert not low.startswith("hello everyone")

    # Verify narration propagation includes surface & blackboard_note
    prep = client.post(
        "/api/teaching/prepare-narration",
        json={"session_id": "lib-test-sess", "lesson_id": lid, "speed": 1.0},
    )
    assert prep.status_code == 200
    first_slide = prep.json()["slides"][0]
    assert first_slide["estimated_total_ms"] > 0
    assert "surface" in first_slide["segments"][0]
    assert "blackboard_note" in first_slide["segments"][0]

    # Persistent lecture catalog CRUD
    lst = client.get("/api/lectures")
    assert lst.status_code == 200
    assert any(x["lesson_id"] == lid for x in lst.json()["lectures"])

    patched = client.patch(
        f"/api/lectures/{lid}",
        json={"lesson_title": "SHM Renamed Lecture", "custom_instructions": "Add more worked examples."},
    )
    assert patched.status_code == 200
    assert patched.json()["lesson_title"] == "SHM Renamed Lecture"

    fetched = client.get(f"/api/lectures/{lid}")
    assert fetched.status_code == 200
    raw_json = json.dumps(fetched.json()).lower()
    assert "api_key" not in raw_json

    # Cleanup
    del_res = client.delete(f"/api/lectures/{lid}")
    assert del_res.status_code == 200
    assert client.get(f"/api/lectures/{lid}").status_code == 404
    client.delete("/api/sessions/lib-test-sess")


def test_lesson_store_disk_persistence_across_restart(tmp_path: Path):
    store1 = LessonStore(persist_dir=tmp_path)
    from backend.schemas.lessons import LessonPlan
    lp = LessonPlan(
        lesson_id="persist_01",
        session_id="s1",
        source_doc_id="d1",
        source_filename="notes.pdf",
        workflow="pdf_to_ppt",
        lesson_title="Saved Across Restart",
        slides=[TeachingSlide(slide_id="s1", slide_number=1, title="Intro", visible_bullets=["Point A"])],
    )
    store1.save(lp)
    assert (tmp_path / "persist_01.json").exists()

    # Simulate fresh server restart reading from same directory
    store2 = LessonStore(persist_dir=tmp_path)
    reloaded = store2.get_by_id("persist_01")
    assert reloaded is not None
    assert reloaded.lesson_title == "Saved Across Restart"
    assert reloaded.slides[0].visible_bullets == ["Point A"]


def test_ai_generated_mode_strips_greetings_and_passes_custom_instructions():
    captured_prompts: list[str] = []

    async def mock_structured(messages, schema=None, **kwargs):
        blob = " ".join(m.content for m in messages)
        captured_prompts.append(blob)
        if "slide_plan" in json.dumps(schema or {}):
            return {
                "lesson_title": "AI Vibrations Course",
                "learning_objectives": ["Understand resonance"],
                "slide_plan": [
                    {"title": "Harmonic Motion", "layout_type": "concept_intro", "source_pages": [1]},
                    {"title": "Resonance Peaks", "layout_type": "mathematical_derivation", "source_pages": [1]},
                ],
            }, {}
        return {
            "title": "Harmonic Motion",
            "visible_bullets": ["Oscillation exchanges kinetic and potential energy"],
            "equations": ["omega_n = sqrt(k/m)"],
            "practical_example": "Suspension spring on a railway coach.",
            "narration_segments": [
                {
                    "spoken_text": "Welcome back everyone! Think of a railway spring bouncing gently.",
                    "blackboard_note": "KE <-> PE exchange",
                    "target_kind": "example",
                    "target_index": 1,
                    "surface": "board",
                    "pose": "explain",
                },
                {
                    "spoken_text": "Here the natural frequency relation governs resonance.",
                    "blackboard_note": "ω_n = √(k/m)",
                    "target_kind": "equation",
                    "target_index": 1,
                    "surface": "board",
                    "pose": "point",
                },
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
        data={"session_id": "ai-cont-sess"},
        files={"file": ("vib.txt", b"Natural frequency omega_n = sqrt(k/m). Resonance amplifies amplitude.", "text/plain")},
    )
    doc_id = up.json()["document"]["doc_id"]

    with patch("backend.teaching.lesson_planner.create_provider", return_value=fake_provider):
        res = client.post(
            "/api/lessons/generate",
            json={
                "session_id": "ai-cont-sess",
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
    assert lesson["generation_mode"] == "ai_generated"
    assert any("Use railway coach analogies." in p for p in captured_prompts)
    # Slide 2 must have stripped "Welcome back everyone!"
    assert not lesson["slides"][1]["narration_segments"][0]["spoken_text"].lower().startswith("welcome back")
    # Equation segment must point to equation element, NOT sequential bullet index
    assert lesson["slides"][1]["narration_segments"][1]["target_element_id"].endswith("_eq1")
    # Secret API key must never appear anywhere in saved lecture JSON
    assert "test-secret-never-saved" not in json.dumps(lesson)
    client.delete(f"/api/lectures/{lesson['lesson_id']}")
    client.delete("/api/sessions/ai-cont-sess")
