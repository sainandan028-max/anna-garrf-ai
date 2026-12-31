"""Milestone 5 automated tests: math verbalization, narration timeline preparation, and playback interrupt/resume."""
from __future__ import annotations

from fastapi.testclient import TestClient

from backend.main import app
from backend.schemas.documents import BoundingBox
from backend.schemas.lessons import (
    LessonPlan,
    NarrationSegment,
    PointerTarget,
    TeachingAction,
    TeachingSlide,
    VisualElement,
)
from backend.teaching.lesson_store import lesson_store
from backend.teaching.playback import prepare_slide_narration, verbalize_math_text


client = TestClient(app)


def _sample_lesson(session_id: str = "m5-sess") -> LessonPlan:
    sl1 = TeachingSlide(
        slide_id="sl-1",
        slide_number=1,
        layout_type="mathematical_derivation",
        title="Stress-Strain Impedance Formula",
        visible_bullets=[
            "Admittance depends on structural stiffness",
            "Resonance peaks reveal damage early",
        ],
        visual_elements=[
            VisualElement(
                element_id="eq-1",
                kind="equation",
                title="Impedance Equation",
                content="Z(\\omega) = \\frac{1}{j\\omega C}",
                bbox=BoundingBox(x0=0.55, y0=0.28, x1=0.93, y1=0.50),
            )
        ],
        teacher_narration=(
            "Welcome to impedance modeling. Let us look closely at Z(\\omega) = \\frac{1}{j\\omega C} "
            "and note how ω^2 shifts when σ changes."
        ),
        pointer_targets=[
            PointerTarget(
                target_element_id="eq-1",
                label="Impedance Eq",
                bbox=BoundingBox(x0=0.72, y0=0.38, x1=0.92, y1=0.52),
            )
        ],
        narration_segments=[
            NarrationSegment(
                segment_id="sl-1_seg_1",
                spoken_text="Welcome to impedance modeling.",
                target_element_id="slide-title",
                pose="welcome",
            ),
            NarrationSegment(
                segment_id="sl-1_seg_2",
                spoken_text="Let us look closely at Z(\\omega) = \\frac{1}{j\\omega C}.",
                target_element_id="eq-1",
                pose="point",
            ),
        ],
        teaching_actions=[
            TeachingAction(action_type="speak", target_element_id="slide-title", pose="welcome"),
            TeachingAction(action_type="point", target_element_id="eq-1", pose="point"),
        ],
        practical_example="Shift in resonance peak indicates local stiffness loss.",
    )
    lesson = LessonPlan(
        lesson_id="les-m5",
        session_id=session_id,
        source_doc_id="doc-m5",
        workflow="pdf_to_ppt",
        lesson_title="EMI Sensing",
        slides=[sl1],
    )
    lesson_store.save(lesson)
    return lesson


def test_math_verbalizer_and_prepare_narration():
    spoken = verbalize_math_text("Let $Y(\\omega) = \\frac{V}{Z}$ where α ≥ β^2 and σ ± 2% → peak.")
    assert "divided by" in spoken
    assert "alpha" in spoken
    assert "greater than or equal to" in spoken
    assert "beta squared" in spoken
    assert "sigma" in spoken
    assert "plus or minus" in spoken
    assert "percent" in spoken
    assert "leads to" in spoken
    assert "$" not in spoken

    lesson = _sample_lesson()
    prep = prepare_slide_narration(lesson.slides[0], speed=1.25)
    assert len(prep.segments) == 2
    assert prep.segments[0].pose == "welcome"
    assert prep.segments[1].target_element_id == "eq-1"
    assert prep.segments[1].pose == "point"
    assert prep.segments[1].bbox is not None
    assert prep.segments[1].action_type == "point"


def test_playback_api_prepare_interrupt_and_resume():
    lesson = _sample_lesson(session_id="m5-api-sess")

    tts_res = client.post("/api/tts/prepare", json={"text": "Note that σ = F/A and Δx ≈ 0.5.", "speed": 1.0})
    assert tts_res.status_code == 200
    td = tts_res.json()
    assert "sigma" in td["spoken_text"]
    assert "delta" in td["spoken_text"].lower()
    assert len(td["segments"]) >= 1

    prep_res = client.post(
        "/api/teaching/prepare-narration",
        json={"session_id": "m5-api-sess", "lesson_id": lesson.lesson_id, "speed": 1.1},
    )
    assert prep_res.status_code == 200
    pd = prep_res.json()
    assert len(pd["slides"]) == 1
    assert len(pd["slides"][0]["segments"]) == 2

    int_res = client.post(
        "/api/sessions/m5-api-sess/playback/interrupt",
        json={
            "lesson_id": lesson.lesson_id,
            "slide_index": 0,
            "segment_index": 1,
            "question": "Why does omega squared appear?",
        },
    )
    assert int_res.status_code == 200
    assert int_res.json()["status"] == "answering"
    assert int_res.json()["interrupted_segment_index"] == 1

    res_res = client.post(
        "/api/sessions/m5-api-sess/playback/resume",
        json={"lesson_id": lesson.lesson_id},
    )
    assert res_res.status_code == 200
    rd = res_res.json()
    assert rd["status"] == "speaking"
    assert rd["slide_index"] == 0
    assert rd["segment_index"] == 1
    assert rd["interrupted_segment_index"] is None

    srv_tts = client.post("/api/tts", json={"text": "Hello class"})
    assert srv_tts.status_code in (200, 501)
    if srv_tts.status_code == 200:
        assert srv_tts.headers["content-type"] == "audio/mpeg"
        assert srv_tts.headers.get("x-tts-voice") == "en-IN-PrabhatNeural"
        assert len(srv_tts.content) > 1000
