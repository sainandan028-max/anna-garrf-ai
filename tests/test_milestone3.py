"""Milestone 3 tests: Intelligent lesson planning (Workflow A PDF & Workflow B PPTX), slide regeneration, and jobs."""

import io
import json
import time
import httpx
from pptx import Presentation
from fastapi.testclient import TestClient

from backend.main import app


client = TestClient(app)


def _sample_pptx_bytes() -> bytes:
    prs = Presentation()
    s1 = prs.slides.add_slide(prs.slide_layouts[1])
    s1.shapes.title.text = "Beam Deflection Fundamentals"
    s1.placeholders[1].text = "Euler-Bernoulli theory: EI * d4w/dx4 = q(x)"
    s1.notes_slide.notes_text_frame.text = "Remind students about flexural rigidity EI."
    s2 = prs.slides.add_slide(prs.slide_layouts[1])
    s2.shapes.title.text = "Cantilever Boundary Conditions"
    s2.placeholders[1].text = "At fixed end x=0: w=0 and dw/dx=0."
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


def test_workflow_a_pdf_lesson_planning_with_mocked_online_ai(monkeypatch):
    sid = "m3-pdf-sess"
    up = client.post(
        "/api/documents/upload",
        data={"session_id": sid},
        files={"file": ("lecture.txt", b"1. Stress and Strain\nHooke's Law states sigma = E * epsilon.\n\n2. Torsion\nShear stress tau = T * r / J.", "text/plain")},
    )
    doc_id = up.json()["document"]["doc_id"]

    async def mock_post(self, url, **kwargs):
        # Return valid plan JSON or slide JSON depending on prompt
        body_str = json.dumps(kwargs.get("json", {}))
        if "slide_plan" in body_str:
            payload = {
                "lesson_title": "Mechanics of Materials Essentials",
                "prerequisites": ["Statics"],
                "learning_objectives": ["Understand Hooke's Law", "Apply torsion equation"],
                "chapters": [{"title": "Core Mechanics", "source_pages": [1]}],
                "slide_plan": [
                    {"title": "Hooke's Law & Elasticity", "layout_type": "mathematical_derivation", "source_pages": [1], "learning_objective": "Relate stress and strain"},
                    {"title": "Torsion of Circular Shafts", "layout_type": "worked_example", "source_pages": [1], "learning_objective": "Compute shear stress"},
                ],
            }
        else:
            payload = {
                "title": "Hooke's Law & Elasticity",
                "visible_bullets": ["Stress is proportional to strain in the elastic regime", "Young's modulus E measures material stiffness"],
                "equations": ["sigma = E * epsilon"],
                "practical_example": "A steel cable stretching under elevator load.",
                "understanding_question": "What happens beyond the yield point?",
                "transition_text": "Now let us apply shear concepts to shaft torsion.",
                "narration_segments": [
                    {"spoken_text": "Look closely here: think of a metal spring pulling back when stretched.", "pose": "explain"},
                    {"spoken_text": "In equation sigma = E * epsilon, E is Young's modulus.", "pose": "point"},
                ],
            }
        return httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": json.dumps(payload)}]}}]},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", mock_post)

    res = client.post(
        "/api/lessons/generate",
        json={
            "session_id": sid,
            "doc_id": doc_id,
            "audience_level": "ug",
            "teaching_style": "indian",
            "config": {
                "mode": "online_api",
                "provider": "gemini",
                "model": "gemini-2.5-flash",
                "api_key": "mock-key",
                "explicit_online_consent": True,
            },
        },
    )
    assert res.status_code == 200
    lesson = res.json()
    assert lesson["workflow"] == "pdf_to_ppt"
    assert lesson["lesson_title"] == "Mechanics of Materials Essentials"
    assert len(lesson["slides"]) == 3  # title + 2 planned slides
    assert lesson["slides"][1]["layout_type"] == "mathematical_derivation"
    assert len(lesson["slides"][1]["teaching_actions"]) >= 2

    # Regenerate single slide
    sl_id = lesson["slides"][1]["slide_id"]
    regen = client.post(
        "/api/lessons/regenerate-slide",
        json={"session_id": sid, "lesson_id": lesson["lesson_id"], "slide_id": sl_id, "instruction": "Add aerospace example"},
    )
    assert regen.status_code == 200
    assert regen.json()["slide_id"] == sl_id
    client.delete(f"/api/sessions/{sid}")


def test_workflow_b_pptx_preserves_original_slides_and_async_job():
    sid = "m3-pptx-sess"
    up = client.post(
        "/api/documents/upload",
        data={"session_id": sid},
        files={"file": ("beams.pptx", _sample_pptx_bytes(), "application/octet-stream")},
    )
    doc_id = up.json()["document"]["doc_id"]

    job_resp = client.post(
        "/api/lessons/generate-async",
        json={"session_id": sid, "doc_id": doc_id, "allow_deterministic_fallback": True},
    )
    assert job_resp.status_code == 200
    jid = job_resp.json()["job_id"]

    for _ in range(25):
        st = client.get(f"/api/jobs/{jid}").json()
        if st["status"] == "completed":
            break
        time.sleep(0.05)

    assert st["status"] == "completed"
    lesson = client.get(f"/api/lessons/{sid}/{st['lesson_id']}").json()
    assert lesson["workflow"] == "pptx_teaching"
    assert len(lesson["slides"]) == 2
    assert lesson["slides"][0]["preserved_original"] is True
    assert lesson["slides"][0]["title"] == "Beam Deflection Fundamentals"
    assert "flexural rigidity" in lesson["slides"][0]["speaker_notes"]
    assert lesson["slides"][1]["title"] == "Cantilever Boundary Conditions"
    client.delete(f"/api/sessions/{sid}")
