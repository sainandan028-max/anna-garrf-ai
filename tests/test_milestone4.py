"""Milestone 4 tests: Theme system, layout overflow validation, and genuine editable PPTX export."""

import io
from pptx import Presentation
from fastapi.testclient import TestClient

from backend.main import app


client = TestClient(app)


def test_themes_and_genuine_editable_pptx_export_with_charts_tables_and_notes():
    themes_resp = client.get("/api/themes")
    assert themes_resp.status_code == 200
    assert any(t["id"] == "garrf_institutional" for t in themes_resp.json()["themes"])

    sid = "m4-pptx-export"
    doc_text = (
        "1. Structural Health Monitoring Overview\n"
        "PZT sensors monitor local stiffness changes.\n"
        "2. Impedance Relation\n"
        "Y(w) = j * w * C * (1 - k^2) governs electromechanical admittance.\n"
        "3. Damage Index Comparison\n"
        "Healthy | 1.2%\n"
        "Crack 2mm | 14.8%\n"
        "Crack 5mm | 31.5%\n"
    ).encode("utf-8")

    up = client.post(
        "/api/documents/upload",
        data={"session_id": sid},
        files={"file": ("shm_notes.txt", doc_text, "text/plain")},
    )
    assert up.status_code == 200
    doc_id = up.json()["document"]["doc_id"]

    # Create a rich multi-layout lesson
    les_resp = client.post(
        "/api/lessons/generate",
        json={"session_id": sid, "doc_id": doc_id, "target_slide_count": 5, "allow_deterministic_fallback": True},
    )
    assert les_resp.status_code == 200
    lesson = les_resp.json()
    lid = lesson["lesson_id"]

    # Enrich one slide with an explicit table + chart_spec + flowchart nodes to test all renderers
    slide_to_edit = lesson["slides"][1]
    slide_to_edit["layout_type"] = "data_chart"
    slide_to_edit["chart_spec"] = {
        "title": "Damage Index vs Crack Depth",
        "chart_type": "column",
        "categories": ["Healthy", "Crack 2mm", "Crack 5mm"],
        "series_name": "RMSD (%)",
        "values": [1.2, 14.8, 31.5],
    }
    client.put(f"/api/lessons/{sid}/{lid}/slides/{slide_to_edit['slide_id']}", json=slide_to_edit)

    if len(lesson["slides"]) > 2:
        sl2 = lesson["slides"][2]
        sl2["layout_type"] = "process_flowchart"
        sl2["diagram_nodes"] = ["Excite PZT", "Measure Admittance", "Compute RMSD", "Detect Damage"]
        client.put(f"/api/lessons/{sid}/{lid}/slides/{sl2['slide_id']}", json=sl2)

    if len(lesson["slides"]) > 3:
        sl3 = lesson["slides"][3]
        sl3["layout_type"] = "comparison_table"
        sl3["tables"] = [[["State", "RMSD (%)"], ["Healthy", "1.2%"], ["Crack 2mm", "14.8%"]]]
        client.put(f"/api/lessons/{sid}/{lid}/slides/{sl3['slide_id']}", json=sl3)

    val_resp = client.post(f"/api/lessons/{sid}/{lid}/validate-layout")
    assert val_resp.status_code == 200
    assert val_resp.json()["ok"] is True

    exp = client.post("/api/export/pptx", json={"session_id": sid, "lesson_id": lid, "theme": "garrf_institutional"})
    assert exp.status_code == 200
    assert "presentationml.presentation" in exp.headers["content-type"]
    assert len(exp.content) > 15000

    # Round-trip open with python-pptx to prove genuine editable PowerPoint structure
    prs = Presentation(io.BytesIO(exp.content))
    assert len(prs.slides) == len(lesson["slides"])
    assert any(s.has_chart for s in prs.slides[1].shapes)
    assert any(s.has_table for s in prs.slides[3].shapes)
    for slide in prs.slides:
        assert len(slide.shapes) >= 2
        assert len(slide.notes_slide.notes_text_frame.text.strip()) > 0

    client.delete(f"/api/sessions/{sid}")
