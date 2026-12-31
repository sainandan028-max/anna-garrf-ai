"""Milestone 10 regression tests: original PPTX visual rendering, workflow separation, semantic pointer targeting, and playback readiness."""
from __future__ import annotations

import io
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE
from pptx.enum.shapes import MSO_SHAPE
from pptx.util import Inches, Pt

from backend.main import app
from backend.schemas.lessons import LessonGenerateRequest, NarrationSegment
from backend.teaching.lesson_planner import _deterministic_slide_from_page, _segments_to_actions
from backend.teaching.playback import prepare_slide_narration
from backend.schemas.documents import BoundingBox, DocumentEquation, DocumentImageInfo, DocumentPageOrSlide


client = TestClient(app)


def _make_styled_pptx_bytes() -> bytes:
    """Create a rich styled PPTX with dark theme background, rounded shape, grouped flowchart, chart, image, table, and speaker notes."""
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)

    # Slide 1: Dark navy background + white bold title + rounded card + diagram PNG
    s1 = prs.slides.add_slide(prs.slide_layouts[6])  # blank
    bg = s1.background
    fill = bg.fill
    fill.solid()
    fill.fore_color.rgb = RGBColor(18, 35, 68)

    title_box = s1.shapes.add_textbox(Inches(0.7), Inches(0.4), Inches(11.5), Inches(1.0))
    tf = title_box.text_frame
    p = tf.paragraphs[0]
    p.text = "Three-Dimensional EMI Transducer Interaction"
    p.font.size = Pt(30)
    p.font.bold = True
    p.font.color.rgb = RGBColor(250, 204, 21)

    card = s1.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(0.7), Inches(1.7), Inches(5.6), Inches(4.5))
    card.fill.solid()
    card.fill.fore_color.rgb = RGBColor(30, 58, 108)
    card_tf = card.text_frame
    card_tf.text = "Admittance signature Y(w) = G(w) + jB(w)\nCaptures local mass and stiffness changes."

    im = Image.new("RGB", (400, 260), (245, 250, 255))
    d = ImageDraw.Draw(im)
    d.rectangle([20, 20, 380, 240], outline=(16, 185, 129), width=5)
    d.text((90, 120), "SPECIMEN SCHEMATIC", fill=(15, 23, 42))
    ibuf = io.BytesIO()
    im.save(ibuf, format="PNG")
    ibuf.seek(0)
    s1.shapes.add_picture(ibuf, Inches(6.8), Inches(1.7), width=Inches(5.5))
    s1.notes_slide.notes_text_frame.text = "Emphasize mass coupling vs massless PZT models."

    # Slide 2: Light slide with native table + native chart
    s2 = prs.slides.add_slide(prs.slide_layouts[6])
    tb_box = s2.shapes.add_textbox(Inches(0.7), Inches(0.35), Inches(10.0), Inches(0.8))
    tb_box.text_frame.text = "Experimental Comparison & Frequency Peaks"

    tbl_shape = s2.shapes.add_table(3, 2, Inches(0.7), Inches(1.5), Inches(5.2), Inches(2.5))
    tbl = tbl_shape.table
    tbl.cell(0, 0).text = "Weight Ratio"
    tbl.cell(0, 1).text = "Shift (Hz)"
    tbl.cell(1, 0).text = "0.33%"
    tbl.cell(1, 1).text = "14.2"
    tbl.cell(2, 0).text = "1.00%"
    tbl.cell(2, 1).text = "41.8"

    cd = CategoryChartData()
    cd.categories = ["10 kHz", "20 kHz", "30 kHz"]
    cd.add_series("Conductance", (1.4, 4.9, 3.2))
    s2.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(6.3), Inches(1.5), Inches(6.2), Inches(4.5), cd)

    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


def test_original_pptx_visual_renders_and_regions_preserved():
    pptx_bytes = _make_styled_pptx_bytes()
    sid = "m10_pptx_vis"
    up = client.post(
        "/api/documents/upload",
        data={"session_id": sid},
        files={"file": ("styled_lecture.pptx", pptx_bytes, "application/vnd.openxmlformats-officedocument.presentationml.presentation")},
    )
    assert up.status_code == 200
    doc = up.json()["document"]
    assert doc["file_type"] == "pptx"
    assert doc["total_pages"] == 2

    # Every PPTX slide must have a real rendered visual URL and normalized shape bounding boxes
    for p in doc["pages"]:
        assert p["slide_render_url"].startswith(f"/api/documents/{sid}/{doc['doc_id']}/visual/")
        assert len(p["regions"]) >= 2

        res = client.get(p["slide_render_url"])
        assert res.status_code == 200
        assert res.headers["content-type"].startswith("image/png")
        rendered_img = Image.open(io.BytesIO(res.content))
        assert rendered_img.width >= 900 and rendered_img.height >= 450

    # Verify Slide 1 dark navy background pixel color (top-left corner is dark, NOT pure white fallback!)
    r1 = client.get(doc["pages"][0]["slide_render_url"])
    im1 = Image.open(io.BytesIO(r1.content)).convert("RGB")
    tl_px = im1.getpixel((5, 5))
    assert tl_px[2] > tl_px[0] and tl_px[0] < 60, f"Expected dark navy background preserved, got {tl_px}"

    # Verify PPTX teaching workflow preserves slide_render_url and preserved_original=True
    gen = client.post(
        "/api/lessons/generate",
        json={
            "session_id": sid,
            "doc_id": doc["doc_id"],
            "audience_level": "pg",
            "allow_deterministic_fallback": True,
        },
    )
    assert gen.status_code == 200
    lesson = gen.json()
    assert lesson["workflow"] == "pptx_teaching"
    assert lesson["audience_level"] == "pg"
    assert len(lesson["slides"]) == 2
    for sl in lesson["slides"]:
        assert sl["preserved_original"] is True
        assert sl["slide_render_url"].startswith(f"/api/documents/{sid}/")


def test_semantic_pointer_does_not_cycle_word_count_blindly():
    page = DocumentPageOrSlide(
        number=1,
        kind="pdf_page",
        title="Ohm Law and Resistance",
        text="Electrical circuits relate voltage, current, and resistance cleanly.",
        equations=[DocumentEquation(equation_index=1, page_or_slide=1, text="V = I * R")],
        images=[
            DocumentImageInfo(
                image_index=1,
                page_or_slide=1,
                kind="figure_region",
                caption="Figure 1. Circuit loop with resistor and ammeter.",
                bbox=BoundingBox(x0=0.1, y0=0.2, x1=0.6, y1=0.7),
            )
        ],
    )
    req = LessonGenerateRequest(session_id="m10_sem", doc_id="d1")
    slide = _deterministic_slide_from_page(1, 2, "Ohm Law and Resistance", "mathematical_derivation", [page], req)

    # Inject 3 segments: conceptual-only (no match), equation discussion, figure discussion
    slide.narration_segments = [
        NarrationSegment(
            segment_id="s1",
            spoken_text="Imagine water flowing gently down a mountain channel as an intuitive analogy for charge moving steadily.",
            target_element_id=None,
            pose="explain",
        ),
        NarrationSegment(
            segment_id="s2",
            spoken_text="Look at the mathematical relation V = I * R where current and resistance balance.",
            target_element_id=None,
            pose="point",
        ),
        NarrationSegment(
            segment_id="s3",
            spoken_text="Examine Figure 1 carefully showing the resistor diagram inside the circuit loop.",
            target_element_id=None,
            pose="point",
        ),
    ]
    segs, _, _ = _segments_to_actions(slide)
    slide.narration_segments = segs
    prep = prepare_slide_narration(slide, speed=1.0)

    # Segment 1 is purely conceptual -> MUST NOT blindly advance to bullet-0 or eq1!
    assert prep.segments[0].target_element_id is None
    # Segment 2 discusses equation V = I * R -> MUST match eq1!
    assert prep.segments[1].target_element_id == "sl_01_eq1"
    # Segment 3 discusses Figure 1 -> MUST match img1 AND propagate its normalized bbox!
    assert prep.segments[2].target_element_id == "sl_01_img1"
    assert prep.segments[2].bbox is not None
    assert abs(prep.segments[2].bbox.x0 - 0.1) < 1e-4


def test_lesson_planner_circuit_breaker_trips_on_provider_auth_error():
    import asyncio
    from backend.providers.base import ProviderError
    from backend.schemas.ai import ModelCapabilities, ProviderConnectionConfig
    from backend.schemas.documents import DocumentIR

    class _FailingProvider:
        def __init__(self):
            self.config = ProviderConnectionConfig(
                mode="online_api",
                provider="gemini",
                model="gemini-2.5-flash",
                api_key="invalid-key",
                explicit_online_consent=True,
            )
            self.calls = 0

        def get_capabilities(self):
            return ModelCapabilities(
                supports_streaming=False,
                supports_structured_output=True,
                supports_vision=False,
            )

        async def generate_structured_output(self, messages, schema, request_id=None):
            self.calls += 1
            raise ProviderError("Invalid API key", status_code=401, code="auth_error")

    pages = [
        DocumentPageOrSlide(number=i, kind="pptx_slide", title=f"Slide {i}", text=f"Content for slide {i} explaining resonance.")
        for i in range(1, 6)
    ]
    doc_ir = DocumentIR(
        doc_id="doc_cb_test",
        filename="five_slides.pptx",
        file_type="pptx",
        title="Five Slides Deck",
        total_pages=5,
        pages=pages,
        checksum="cb_checksum_5",
    )
    failing = _FailingProvider()
    req = LessonGenerateRequest(session_id="cb_sess", doc_id="doc_cb_test", allow_deterministic_fallback=True, bypass_cache=True)
    plan = asyncio.run(__import__("backend.teaching.lesson_planner", fromlist=["generate_lesson_plan"]).generate_lesson_plan(doc_ir, req, provider_override=failing))
    assert failing.calls == 1, f"Expected circuit breaker to stop after 1 auth failure, got {failing.calls} calls"
    assert len(plan.slides) == 5
    assert any("Stopped retrying external AI" in w for w in plan.warnings)
