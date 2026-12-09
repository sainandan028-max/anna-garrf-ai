"""Milestone 6 End-to-End verification covering Workflow A (PDF -> PPTX -> Continuous Teaching + Q&A),
Workflow B (PPTX -> Continuous Teaching), and resilient error handling."""
from __future__ import annotations

import io
import json
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from pptx import Presentation

from backend.main import app
from backend.providers.base import ProviderError
from backend.schemas.ai import ChatResponse, ModelCapabilities, ProviderConnectionConfig


client = TestClient(app)


def _make_sample_pdf_bytes() -> bytes:
    """Create a real multi-page academic engineering PDF readable by pdfplumber."""
    pages = [
        "Electromechanical Impedance Structural Health Monitoring\n"
        "The electrical admittance Y(w) = I(w) / V(w) couples piezoelectric transducer capacitance C0\n"
        "with host structure mechanical impedance Z_s(w). Damage reduces stiffness k and shifts omega_n.",
        "Comparison of Resonance Metrics and Experimental Gains\n"
        "Baseline undamaged peak at 42.5 kHz showed 1.2 ohm shift while crack stage 2 shifted 14.8 percent.\n"
        "Equation: Delta f_n = -0.5 * f_n * (Delta k / k). Pipeline: Acquire -> FFT -> RMSD -> Alert.",
    ]
    objs: list[bytes] = []
    objs.append(b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n")
    objs.append(b"2 0 obj\n<< /Type /Pages /Kids [3 0 R 4 0 R] /Count 2 >>\nendobj\n")
    font_obj_num = 7
    content_nums = [5, 6]
    for idx, cnum in enumerate(content_nums):
        pnum = 3 + idx
        objs.append(
            f"{pnum} 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 {font_obj_num} 0 R >> >> /Contents {cnum} 0 R >>\nendobj\n".encode("latin1")
        )
    for idx, cnum in enumerate(content_nums):
        lines = pages[idx].split("\n")
        stream_lines = ["BT", "/F1 12 Tf", "50 740 Td"]
        for line in lines:
            safe = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            stream_lines.append(f"({safe}) Tj")
            stream_lines.append("0 -18 Td")
        stream_lines.append("ET")
        stream_data = "\n".join(stream_lines).encode("latin1")
        objs.append(
            f"{cnum} 0 obj\n<< /Length {len(stream_data)} >>\nstream\n".encode("latin1")
            + stream_data
            + b"\nendstream\nendobj\n"
        )
    objs.append(b"7 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n")

    buf = io.BytesIO()
    buf.write(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(buf.tell())
        buf.write(obj)
    xref_pos = buf.tell()
    buf.write(f"xref\n0 {len(objs) + 1}\n".encode("latin1"))
    buf.write(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        buf.write(f"{off:010d} 00000 n \n".encode("latin1"))
    buf.write(
        f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("latin1")
    )
    return buf.getvalue()


def _make_sample_pptx_bytes() -> bytes:
    prs = Presentation()
    for title, body in [
        ("Introduction to Beam Vibrations", "Euler-Bernoulli beam equation governs bending stiffness EI."),
        ("Modal Damping & Damage Index", "RMSD rises sharply once micro-cracks cross 2.0 mm depth."),
    ]:
        sl = prs.slides.add_slide(prs.slide_layouts[1])
        sl.shapes.title.text = title
        sl.placeholders[1].text = body
    out = io.BytesIO()
    prs.save(out)
    return out.getvalue()


def _mk_chat_resp(content: str) -> ChatResponse:
    return ChatResponse(
        request_id="req-e2e",
        mode="online_api",
        provider="gemini",
        model="gemini-2.5-flash",
        content=content,
        capabilities=ModelCapabilities(),
        latency_ms=10.0,
    )


def test_e2e_workflow_a_pdf_to_pptx_playback_and_qa(tmp_path):
    pdf_bytes = _make_sample_pdf_bytes()
    up = client.post(
        "/api/documents/upload",
        data={"session_id": "e2e-wf-a"},
        files={"file": ("emi_shm_lecture.pdf", pdf_bytes, "application/pdf")},
    )
    assert up.status_code == 200
    doc_id = up.json()["document"]["doc_id"]
    assert up.json()["document"]["total_pages"] == 2

    plan_payload = {
        "lesson_title": "EMI Structural Health Monitoring",
        "prerequisites": ["Complex impedance"],
        "learning_objectives": ["Understand admittance Y(w)", "Interpret frequency shifts"],
        "chapters": [{"title": "Core Theory", "source_pages": [1, 2]}],
        "slide_plan": [
            {"title": "Electromechanical Impedance Foundations", "layout_type": "mathematical_derivation", "source_pages": [1], "learning_objective": "Relate admittance to stiffness"},
            {"title": "Damage Stage Comparison & Signal Flow", "layout_type": "data_chart", "source_pages": [2], "learning_objective": "Compare crack stages"},
            {"title": "Experimental Results Summary Table", "layout_type": "comparison_table", "source_pages": [2], "learning_objective": "Tabulate crack shifts"},
        ],
    }

    slide1_payload = {
        "slide_number": 1,
        "title": "Electromechanical Impedance Foundations",
        "learning_objective": "Relate admittance to structural stiffness",
        "source_refs": [1],
        "layout_type": "mathematical_derivation",
        "visible_bullets": [
            "PZT patch electrical admittance couples with structure Z_s(w)",
            "Stiffness loss shifts resonant peaks downward",
        ],
        "equations": ["Y(\\omega) = j\\omega \\cdot C_0"],
        "teacher_narration": "Welcome to EMI monitoring. Let us examine Y(\\omega) carefully.",
        "narration_segments": [
            {"segment_id": "s1_1", "spoken_text": "Welcome to EMI monitoring.", "target_element_id": "slide-title", "pose": "welcome"},
            {"segment_id": "s1_2", "spoken_text": "Look at Y(\\omega) on the board.", "target_element_id": "eq-1", "pose": "point"},
        ],
        "practical_example": "Bridge gusset plate crack detection at 42.5 kHz.",
        "understanding_question": "Why does resonance frequency drop as stiffness k decreases?",
    }

    slide2_payload = {
        "slide_number": 2,
        "title": "Damage Stage Comparison & Signal Flow",
        "learning_objective": "Compare crack stages and processing pipeline",
        "source_refs": [2],
        "layout_type": "data_chart",
        "visible_bullets": [
            "Baseline undamaged state shows 1.2 ohm shift",
            "Crack stage 2 exhibits 14.8 percent metric growth",
        ],
        "chart_spec": {
            "title": "RMSD Growth Across Damage States",
            "chart_type": "column",
            "categories": ["Baseline", "Stage 1", "Stage 2"],
            "series_name": "RMSD %",
            "values": [1.2, 6.4, 14.8],
        },
        "diagram_nodes": ["Acquire", "FFT", "RMSD", "Alert"],
        "tables": [[["State", "Shift"], ["Undamaged", "1.2 ohm"], ["Stage 2", "14.8%"]]],
        "teacher_narration": "Next, look at the experimental chart and pipeline.",
        "practical_example": "Automated SMS alerts on railway girder sensors.",
    }

    async def smart_structured(messages, schema=None, **kwargs):
        prompt_blob = " ".join(m.content for m in messages)
        if "structured university lesson plan" in prompt_blob or "slide_plan" in json.dumps(schema or {}):
            return plan_payload, 10.0
        if "Damage Stage" in prompt_blob:
            return slide2_payload, 10.0
        if "Summary Table" in prompt_blob:
            return {
                "slide_number": 3,
                "title": "Experimental Results Summary Table",
                "source_refs": [2],
                "layout_type": "comparison_table",
                "visible_bullets": ["Stage 2 increases shift over 12x vs baseline"],
                "teacher_narration": "Review the benchmark measurements in this table.",
            }, 10.0
        return slide1_payload, 10.0

    fake_provider = AsyncMock()
    fake_provider.config = ProviderConnectionConfig(
        mode="online_api",
        provider="gemini",
        model="gemini-2.5-flash",
        api_key="test-key",
        explicit_online_consent=True,
    )
    fake_provider.generate_structured_output = AsyncMock(side_effect=smart_structured)

    with patch("backend.teaching.lesson_planner.create_provider", return_value=fake_provider):
        gen = client.post(
            "/api/lessons/generate",
            json={
                "session_id": "e2e-wf-a",
                "doc_id": doc_id,
                "theme": "garrf_institutional",
                "config": {
                    "mode": "online_api",
                    "provider": "gemini",
                    "model": "gemini-2.5-flash",
                    "api_key": "test-key",
                    "explicit_online_consent": True,
                },
            },
        )
    assert gen.status_code == 200
    lesson = gen.json()
    lesson_id = lesson["lesson_id"]
    assert len(lesson["slides"]) == 4

    val = client.post(f"/api/lessons/e2e-wf-a/{lesson_id}/validate-layout")
    assert val.status_code == 200
    assert val.json()["ok"] is True

    # Attach native chart on slide 2 and native comparison table on slide 3
    sl2 = lesson["slides"][2]
    sl2["chart_spec"] = slide2_payload["chart_spec"]
    assert client.put(f"/api/lessons/e2e-wf-a/{lesson_id}/slides/{sl2['slide_id']}", json=sl2).status_code == 200

    sl3 = lesson["slides"][3]
    sl3["tables"] = [[["State", "Shift"], ["Undamaged", "1.2 ohm"], ["Stage 2", "14.8%"]]]
    assert client.put(f"/api/lessons/e2e-wf-a/{lesson_id}/slides/{sl3['slide_id']}", json=sl3).status_code == 200

    pptx_res = client.post(
        "/api/export/pptx",
        json={"session_id": "e2e-wf-a", "lesson_id": lesson_id, "theme": "garrf_institutional"},
    )
    assert pptx_res.status_code == 200
    assert pptx_res.headers["content-type"] == "application/vnd.openxmlformats-officedocument.presentationml.presentation"

    sample_path = tmp_path / "sample_anna_garrf.pptx"
    sample_path.write_bytes(pptx_res.content)
    prs = Presentation(str(sample_path))
    assert len(prs.slides) == 4
    assert any(sh.has_chart for sl in prs.slides for sh in sl.shapes)
    assert any(sh.has_table for sl in prs.slides for sh in sl.shapes)
    assert any(sl.has_notes_slide and sl.notes_slide.notes_text_frame.text.strip() for sl in prs.slides)

    # Narration timeline & interruption/resume
    prep = client.post(
        "/api/teaching/prepare-narration",
        json={"session_id": "e2e-wf-a", "lesson_id": lesson_id, "speed": 1.0},
    )
    assert prep.status_code == 200
    assert "omega" in prep.json()["slides"][1]["spoken_full_text"]

    inter = client.post(
        "/api/sessions/e2e-wf-a/playback/interrupt",
        json={"lesson_id": lesson_id, "slide_index": 1, "segment_index": 0, "question": "What is Stage 2 shift?"},
    )
    assert inter.status_code == 200

    qa = client.post(
        "/api/qa/ask",
        json={
            "session_id": "e2e-wf-a",
            "question": "What happened at crack stage 2?",
            "allow_extractive_fallback": True,
        },
    )
    assert qa.status_code == 200
    assert "14.8" in qa.json()["answer"]

    resumed = client.post("/api/sessions/e2e-wf-a/playback/resume", json={"lesson_id": lesson_id})
    assert resumed.status_code == 200
    assert resumed.json()["slide_index"] == 1
    assert resumed.json()["segment_index"] == 0


def test_e2e_workflow_b_pptx_and_malformed_json_resilience():
    pptx_bytes = _make_sample_pptx_bytes()
    up = client.post(
        "/api/documents/upload",
        data={"session_id": "e2e-wf-b"},
        files={"file": ("deck.pptx", pptx_bytes, "application/vnd.openxmlformats-officedocument.presentationml.presentation")},
    )
    assert up.status_code == 200
    doc_id = up.json()["document"]["doc_id"]

    # Simulate malformed JSON from provider -> must fall back deterministically without crashing
    bad_provider = AsyncMock()
    bad_provider.config = ProviderConnectionConfig(
        mode="online_api",
        provider="gemini",
        model="gemini-2.5-flash",
        api_key="test-key",
        explicit_online_consent=True,
    )
    bad_provider.generate_structured_output = AsyncMock(
        side_effect=ProviderError("Malformed JSON returned by AI", status_code=502, code="malformed_json")
    )
    with patch("backend.teaching.lesson_planner.create_provider", return_value=bad_provider):
        gen = client.post(
            "/api/lessons/generate",
            json={
                "session_id": "e2e-wf-b",
                "doc_id": doc_id,
                "allow_deterministic_fallback": True,
                "config": {
                    "mode": "online_api",
                    "provider": "gemini",
                    "model": "gemini-2.5-flash",
                    "api_key": "test-key",
                    "explicit_online_consent": True,
                },
            },
        )
    assert gen.status_code == 200
    lesson = gen.json()
    assert lesson["workflow"] == "pptx_teaching"
    assert len(lesson["slides"]) == 2
    assert all(sl["preserved_original"] for sl in lesson["slides"])
    assert "Euler-Bernoulli" in " ".join(lesson["slides"][0]["visible_bullets"])
