"""Regression tests for defects uncovered during ACHARYA final stabilization."""

import asyncio
import io
from pathlib import Path

from fastapi.testclient import TestClient
from pptx import Presentation

from backend.documents.extractor import _is_meaningful_table, _pick_pdf_title, extract_document_with_assets
from backend.documents.pptx_renderer import render_pptx_slides
from backend.main import app
from backend.presentations.pptx_exporter import export_lesson_to_pptx
from backend.schemas.lessons import LessonGenerateRequest
from backend.teaching.lesson_planner import generate_lesson_plan
from backend.teaching.lesson_store import LessonStore, lesson_store


def test_pdf_table_filter_rejects_empty_and_prose_boxes():
    assert _is_meaningful_table([["", "", ""], ["", "", ""]]) is False
    assert _is_meaningful_table([["", "Parallel Programming with OpenMP"], ["", ""]]) is False
    assert _is_meaningful_table([["Only one col"], ["Still one col"]]) is False
    assert _is_meaningful_table([
        ["double A[1000]; omp_set_num_threads(4); #pragma omp parallel for private(i) schedule(static) reduction(+:sum)", ""],
        ["", "double A[1000]; omp_set_num_threads(4); #pragma omp parallel for private(i) schedule(static) reduction(+:sum)"],
    ]) is False
    # Genuine structured comparison table passes
    assert _is_meaningful_table([
        ["Sensor", "Bandwidth", "Metric"],
        ["PZT", "10-400 kHz", "Admittance"],
        ["Accelerometer", "0.5-1000 Hz", "Frequency"],
    ]) is True


def test_pdf_title_skips_bare_page_numbers():
    assert _pick_pdf_title([], ["1", "Parallel Programming with OpenMP", "Details"], 1) == "Parallel Programming with OpenMP"
    assert _pick_pdf_title(["2"], ["2", "What is OpenMP?"], 2) == "What is OpenMP?"
    assert _pick_pdf_title([], ["12", ""], 12) == "Page 12"


def test_lesson_store_persists_signatures_and_prunes_on_delete(tmp_path: Path):
    txt_bytes = b"Thermodynamics\nEntropy measures disorder in an isolated system.\nSecond law governs directionality."
    ir, _ = extract_document_with_assets(txt_bytes, "thermo.txt")
    req = LessonGenerateRequest(
        session_id="sig-sess",
        doc_id=ir.doc_id,
        lecture_title="Thermo Test",
        target_slide_count=4,
        allow_deterministic_fallback=True,
        bypass_cache=True,
    )
    plan = asyncio.run(generate_lesson_plan(ir, req))
    s1 = LessonStore(persist_dir=tmp_path)
    s1.save(plan, signature="sig_abc_123")
    assert (tmp_path / "_signatures.json").exists()

    s2 = LessonStore(persist_dir=tmp_path)
    hit = s2.get_by_signature("sig-sess", "sig_abc_123")
    assert hit is not None and hit.lesson_id == plan.lesson_id and hit.cache_hit is True

    assert s2.delete(plan.lesson_id) is True
    assert s2.get_by_signature("sig-sess", "sig_abc_123") is None
    s3 = LessonStore(persist_dir=tmp_path)
    assert s3.get_by_signature("sig-sess", "sig_abc_123") is None


def test_no_hardcoded_shm_example_and_clean_pptx_export_cross_session():
    txt_bytes = b"Compiler Design\nBottom-up parsing builds a parse tree from leaves to root.\nShift-reduce parsers use a stack."
    ir, _ = extract_document_with_assets(txt_bytes, "compiler.txt")
    req = LessonGenerateRequest(
        session_id="orig-sess-123",
        doc_id=ir.doc_id,
        lecture_title="Compiler Bottom-Up Parsing",
        target_slide_count=4,
        allow_deterministic_fallback=True,
        bypass_cache=True,
    )
    plan = asyncio.run(generate_lesson_plan(ir, req))
    try:
        for sl in plan.slides:
            assert "physical structures or signals" not in (sl.practical_example or "").lower()

        raw_pptx, _ = export_lesson_to_pptx(plan)
        prs = Presentation(io.BytesIO(raw_pptx))
        assert len(prs.slides) == len(plan.slides)
        for sl in prs.slides:
            for sh in sl.shapes:
                if getattr(sh, "has_text_frame", False):
                    for para in sh.text_frame.paragraphs:
                        assert not para.text.strip().startswith("• •"), f"Double bullet found: {para.text!r}"

        # Renderer handles exported PPTX cleanly without variable shadowing
        pngs, _, mode = render_pptx_slides(raw_pptx)
        assert len(pngs) == len(plan.slides)
        assert mode

        # Cross-session export endpoint works after page reload with new session_id
        client = TestClient(app)
        resp = client.post(
            "/api/export/pptx",
            json={"session_id": "new-session-after-reload", "lesson_id": plan.lesson_id, "theme": "garrf_institutional"},
        )
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("application/vnd.openxmlformats-officedocument")
    finally:
        lesson_store.delete(plan.lesson_id)


def test_private_network_preflight_allows_render_to_local_companion():
    client = TestClient(app)
    resp = client.options(
        "/api/garrf-anna/status",
        headers={
            "Origin": "https://anna-garrf-ai-demo.onrender.com",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Private-Network": "true",
        },
    )
    assert resp.status_code == 200
    assert resp.headers.get("access-control-allow-private-network") == "true"
