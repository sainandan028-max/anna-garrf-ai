"""Milestone 2 tests: Real PDF/PPTX/DOCX extraction, security guards, session isolation, and RAG Q&A."""

import io
from pathlib import Path
from docx import Document as DocxDocument
from pptx import Presentation
import httpx
from fastapi.testclient import TestClient

from backend.main import app


client = TestClient(app)
FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"


def _make_sample_pptx() -> bytes:
    prs = Presentation()
    s1 = prs.slides.add_slide(prs.slide_layouts[1])
    s1.shapes.title.text = "Electromechanical Impedance (EMI)"
    s1.placeholders[1].text = "PZT patches sense structural stiffness changes via admittance Y(w)."
    s1.notes_slide.notes_text_frame.text = "Emphasize high-frequency kHz excitation range for local damage."

    s2 = prs.slides.add_slide(prs.slide_layouts[1])
    s2.shapes.title.text = "RMSD Damage Metric"
    s2.placeholders[1].text = "RMSD = sqrt(sum((G_i - G0_i)^2) / sum(G0_i^2))"
    tbl_shape = s2.shapes.add_table(2, 2, 100000, 3000000, 4000000, 1000000)
    tbl_shape.table.cell(0, 0).text = "Frequency"
    tbl_shape.table.cell(0, 1).text = "Damage Index"
    tbl_shape.table.cell(1, 0).text = "150 kHz"
    tbl_shape.table.cell(1, 1).text = "12.4%"

    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


def _make_sample_docx() -> bytes:
    doc = DocxDocument()
    doc.add_heading("1. Beam Bending Basics", level=1)
    doc.add_paragraph("Euler-Bernoulli beam theory relates bending moment M to curvature via M = E * I * d2w/dx2.")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def test_real_pdf_pptx_docx_extraction_and_session_isolation():
    sid_a = "sess-alpha"
    sid_b = "sess-beta"

    # 1. Real PPTX extraction
    pptx_bytes = _make_sample_pptx()
    up_pptx = client.post(
        "/api/documents/upload",
        data={"session_id": sid_a},
        files={"file": ("emi_lecture.pptx", pptx_bytes, "application/vnd.openxmlformats-officedocument.presentationml.presentation")},
    )
    assert up_pptx.status_code == 200
    d_pptx = up_pptx.json()["document"]
    assert d_pptx["file_type"] == "pptx"
    assert d_pptx["total_pages"] == 2
    assert "Electromechanical Impedance" in d_pptx["pages"][0]["title"]
    assert "kHz" in d_pptx["pages"][0]["speaker_notes"]
    assert len(d_pptx["pages"][1]["tables"]) == 1
    assert len(d_pptx["pages"][1]["equations"]) >= 1

    # 2. Real DOCX extraction
    up_docx = client.post(
        "/api/documents/upload",
        data={"session_id": sid_a},
        files={"file": ("beams.docx", _make_sample_docx(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
    )
    assert up_docx.status_code == 200
    assert up_docx.json()["document"]["file_type"] == "docx"

    # 3. Real PDF extraction using standalone test fixture (help_shm.pdf)
    pdf_path = FIXTURES_DIR / "help_shm.pdf"
    assert pdf_path.exists()
    up_pdf = client.post(
        "/api/documents/upload",
        data={"session_id": sid_a},
        files={"file": ("help_shm.pdf", pdf_path.read_bytes(), "application/pdf")},
    )
    assert up_pdf.status_code == 200
    d_pdf = up_pdf.json()["document"]
    assert d_pdf["file_type"] == "pdf"
    assert d_pdf["total_pages"] >= 1

    # 4. Session isolation check
    list_b = client.get(f"/api/documents/{sid_b}")
    assert list_b.status_code == 200
    assert list_b.json()["documents"] == []

    # Clean up session
    del_resp = client.delete(f"/api/sessions/{sid_a}")
    assert del_resp.status_code == 200
    assert del_resp.json()["deleted"] is True


def test_upload_security_rejects_bad_types_and_sanitizes_names():
    bad = client.post(
        "/api/documents/upload",
        data={"session_id": "sec-test"},
        files={"file": ("malware.exe", b"MZ...", "application/octet-stream")},
    )
    assert bad.status_code == 400

    trav = client.post(
        "/api/documents/upload",
        data={"session_id": "sec-test"},
        files={"file": ("../../etc/notes.txt", b"Shear force V = dM/dx", "text/plain")},
    )
    assert trav.status_code == 200
    assert "/" not in trav.json()["document"]["filename"]
    assert ".." not in trav.json()["document"]["filename"]
    client.delete("/api/sessions/sec-test")


def test_rag_qa_grounding_and_mocked_online_synthesis(monkeypatch):
    sid = "qa-session"
    client.post(
        "/api/documents/upload",
        data={"session_id": sid},
        files={"file": ("emi_lecture.pptx", _make_sample_pptx(), "application/octet-stream")},
    )

    # 1. Grounded extractive fallback without external API key
    r_fb = client.post(
        "/api/qa/ask",
        json={
            "session_id": sid,
            "question": "How is the RMSD damage metric defined and what happens at 150 kHz?",
            "current_page_or_slide": 2,
            "allow_extractive_fallback": True,
        },
    )
    assert r_fb.status_code == 200
    fb_data = r_fb.json()
    assert fb_data["evidence_found"] is True
    assert any(c["page_or_slide"] == 2 for c in fb_data["citations"])
    assert "12.4%" in fb_data["answer"] or "RMSD" in fb_data["answer"]

    # 2. Unrelated question with no evidence
    r_none = client.post(
        "/api/qa/ask",
        json={
            "session_id": sid,
            "question": "What is the capital of Mars in 2099?",
            "allow_extractive_fallback": True,
        },
    )
    assert r_none.status_code == 200
    assert r_none.json()["evidence_found"] is False
    assert "does not establish" in r_none.json()["answer"]

    # 3. Mocked Online API Q&A synthesis verifying anti-injection <source_evidence> wrapper
    captured = {}

    async def mock_post(self, url, **kwargs):
        captured["json"] = kwargs.get("json")
        return httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": "Look closely at Slide 2 [Slide 2]: RMSD compares baseline G0_i against G_i."}]}}]},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", mock_post)
    r_ai = client.post(
        "/api/qa/ask",
        json={
            "session_id": sid,
            "question": "Explain RMSD simply.",
            "current_page_or_slide": 2,
            "current_slide_title": "RMSD Damage Metric",
            "config": {
                "mode": "online_api",
                "provider": "gemini",
                "model": "gemini-2.5-flash",
                "api_key": "mock-key",
                "explicit_online_consent": True,
            },
        },
    )
    assert r_ai.status_code == 200
    ai_data = r_ai.json()
    assert "[Slide 2]" in ai_data["answer"]
    assert "<source_evidence" in captured["json"]["contents"][0]["parts"][0]["text"]
    client.delete(f"/api/sessions/{sid}")
