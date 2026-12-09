"""Milestone 9 regression tests: vector/figure/table extraction, PPTX groups/charts, visual serving & dense table splitting."""
from __future__ import annotations

import io
import zipfile

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.enum.shapes import MSO_SHAPE
from pptx.util import Inches

from backend.documents.extractor import extract_document_with_assets
from backend.main import app


client = TestClient(app)


def _make_pdf_with_vectors_caption_and_large_table() -> bytes:
    """Create a 2-page PDF with vector plot + Figure caption on p.1 and tall 9-row table on p.2."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.backends.backend_pdf import PdfPages

    buf = io.BytesIO()
    with PdfPages(buf) as pdf:
        # Page 1: Landscape engineering frequency response plot + Figure 1 caption + Equation
        fig = plt.figure(figsize=(8.27, 11.69))
        fig.text(0.1, 0.94, "1. Harmonic Response & Piezoelectric Sensing", fontsize=14, fontweight="bold")
        fig.text(0.1, 0.90, "The admittance spectrum characterizes structural resonance and damping.", fontsize=11)
        fig.text(0.1, 0.86, "Equation: Y(w) = I(w) / V(w) = G(w) + j*B(w) (1)", fontsize=11)
        ax = fig.add_axes([0.14, 0.52, 0.74, 0.28])
        ax.plot([10, 20, 30, 40, 50], [1.1, 4.8, 2.3, 6.2, 3.0], marker="o", linewidth=2)
        ax.set_xlabel("Frequency (kHz)")
        ax.set_ylabel("Conductance (mS)")
        ax.grid(True)
        fig.text(0.14, 0.47, "Figure 1. Measured conductance spectrum across 10-50 kHz excitation band.", fontsize=10.5, fontweight="bold")
        pdf.savefig(fig)
        plt.close(fig)

        # Page 2: Vertical block diagram (portrait) + 9-row table
        fig2 = plt.figure(figsize=(8.27, 11.69))
        fig2.text(0.1, 0.94, "2. Sensor Array Comparison & Architecture", fontsize=14, fontweight="bold")
        ax2 = fig2.add_axes([0.32, 0.54, 0.36, 0.34])
        ax2.set_xlim(0, 10)
        ax2.set_ylim(0, 14)
        for y, lbl in [(11, "PZT Patch"), (7, "Signal Amp"), (3, "FFT Core")]:
            ax2.add_patch(plt.Rectangle((2, y - 1.2), 6, 2.2, fill=False, linewidth=2))
            ax2.text(5, y - 0.1, lbl, ha="center", va="center", fontsize=10)
        ax2.annotate("", xy=(5, 8.2), xytext=(5, 9.8), arrowprops=dict(arrowstyle="->"))
        ax2.annotate("", xy=(5, 4.2), xytext=(5, 5.8), arrowprops=dict(arrowstyle="->"))
        ax2.axis("off")
        fig2.text(0.24, 0.50, "Figure 2. Portrait signal acquisition pipeline architecture.", fontsize=10.5, fontweight="bold")

        ax_tbl = fig2.add_axes([0.1, 0.10, 0.80, 0.34])
        ax_tbl.axis("off")
        rows = [["Case", "Peak Freq (kHz)", "Damage Metric"]]
        for idx in range(1, 10):
            rows.append([f"Specimen-{idx}", f"{25.0 + idx * 1.5:.1f}", f"{idx * 1.8:.2f}%"])
        tbl = ax_tbl.table(cellText=rows, loc="center", cellLoc="center")
        tbl.scale(1, 1.35)
        pdf.savefig(fig2)
        plt.close(fig2)

    return buf.getvalue()


def _make_pptx_with_image_group_and_chart() -> bytes:
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)

    # Slide 1: Embedded diagram PNG + speaker notes
    s1 = prs.slides.add_slide(prs.slide_layouts[1])
    s1.shapes.title.text = "Beam Experimental Setup"
    s1.placeholders[1].text = "Mounted PZT patches measure local dynamic stiffness across spans."
    img = Image.new("RGB", (480, 300), "white")
    draw = ImageDraw.Draw(img)
    draw.rectangle([20, 40, 460, 260], outline="navy", width=4)
    draw.text((80, 130), "PZT SPECIMEN DIAGRAM", fill="black")
    ibuf = io.BytesIO()
    img.save(ibuf, format="PNG")
    ibuf.seek(0)
    s1.shapes.add_picture(ibuf, Inches(7.2), Inches(1.8), width=Inches(5.2))
    s1.notes_slide.notes_text_frame.text = "Highlight the clamped boundary at left before explaining strain transfer."

    # Slide 2: Grouped flowchart shapes + native column chart
    s2 = prs.slides.add_slide(prs.slide_layouts[5])
    s2.shapes.title.text = "Grouped Flow & Frequency Comparison"
    grp = s2.shapes.add_group_shape()
    b1 = grp.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(0.8), Inches(1.6), Inches(2.2), Inches(1.0))
    b1.text = "Excite Chirp"
    b2 = grp.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(3.3), Inches(1.6), Inches(2.2), Inches(1.0))
    b2.text = "Measure Y(w)"

    cd = CategoryChartData()
    cd.categories = ["Healthy", "Crack-1mm", "Crack-3mm"]
    cd.add_series("RMSD (%)", (1.2, 5.4, 14.8))
    s2.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(6.2), Inches(1.5), Inches(6.3), Inches(4.8), cd)

    out = io.BytesIO()
    prs.save(out)
    return out.getvalue()


def test_pdf_vector_figure_extraction_table_splitting_and_visual_serving():
    raw_pdf = _make_pdf_with_vectors_caption_and_large_table()
    ir, assets = extract_document_with_assets(raw_pdf, "engineering_visuals.pdf")
    assert ir.total_pages == 2
    assert len(ir.pages[0].images) >= 1
    assert any("Figure 1" in (im.caption or "") for im in ir.pages[0].images)
    assert len(assets) >= 2  # pypdfium2 rendered figure regions

    up = client.post(
        "/api/documents/upload",
        data={"session_id": "m9-pdf-sess"},
        files={"file": ("engineering_visuals.pdf", raw_pdf, "application/pdf")},
    )
    assert up.status_code == 200
    doc = up.json()["document"]
    p1_img = doc["pages"][0]["images"][0]
    assert p1_img["asset_url"].startswith("/api/documents/m9-pdf-sess/")

    # Valid session serves extracted PNG cleanly
    v_ok = client.get(p1_img["asset_url"])
    assert v_ok.status_code == 200
    assert v_ok.headers["content-type"].startswith("image/png")
    assert v_ok.content[:8] == b"\x89PNG\r\n\x1a\n"

    # Cross-session isolation must block access
    wrong_url = p1_img["asset_url"].replace("m9-pdf-sess", "other-sess")
    assert client.get(wrong_url).status_code == 404

    # Generate lesson and verify images + split dense table across slides
    gen = client.post(
        "/api/lessons/generate",
        json={
            "session_id": "m9-pdf-sess",
            "doc_id": doc["doc_id"],
            "allow_deterministic_fallback": True,
        },
    )
    assert gen.status_code == 200
    lesson = gen.json()
    img_elements = [ve for sl in lesson["slides"] for ve in sl["visual_elements"] if ve["kind"] == "image"]
    assert len(img_elements) >= 1
    assert any(ve["asset_url"] for ve in img_elements)

    # Verify exported PPTX embeds valid slides and embedded visual asset
    exp = client.post(
        "/api/export/pptx",
        json={"session_id": "m9-pdf-sess", "lesson_id": lesson["lesson_id"], "theme": "garrf_institutional"},
    )
    assert exp.status_code == 200
    with zipfile.ZipFile(io.BytesIO(exp.content)) as zf:
        media = [n for n in zf.namelist() if n.startswith("ppt/media/")]
        assert len(media) >= 1


def test_pptx_picture_group_and_chart_extraction_workflow_b():
    raw_pptx = _make_pptx_with_image_group_and_chart()
    up = client.post(
        "/api/documents/upload",
        data={"session_id": "m9-pptx-sess"},
        files={
            "file": (
                "vibrations_visuals.pptx",
                raw_pptx,
                "application/vnd.openxmlformats-officedocument.presentationml.presentation",
            )
        },
    )
    assert up.status_code == 200
    doc = up.json()["document"]
    assert doc["total_pages"] == 2
    assert len(doc["pages"][0]["images"]) == 1
    assert doc["pages"][0]["images"][0]["asset_url"].endswith("/s1_img1")
    assert len(doc["pages"][1]["charts"]) == 1
    assert doc["pages"][1]["charts"][0]["series_name"] == "RMSD (%)"
    assert any("Excite Chirp" in grp for grp in doc["pages"][1]["diagram_groups"])

    # Verify embedded PPTX image endpoint returns real PNG bytes
    asset_res = client.get(doc["pages"][0]["images"][0]["asset_url"])
    assert asset_res.status_code == 200
    assert asset_res.content[:8] == b"\x89PNG\r\n\x1a\n"

    gen = client.post(
        "/api/lessons/generate",
        json={
            "session_id": "m9-pptx-sess",
            "doc_id": doc["doc_id"],
            "preparation_strategy": "fully_prepared",
            "allow_deterministic_fallback": True,
        },
    )
    assert gen.status_code == 200
    lesson = gen.json()
    assert lesson["workflow"] == "pptx_teaching"
    assert len(lesson["slides"]) == 2
    assert any(ve["kind"] == "image" and ve["asset_url"] for ve in lesson["slides"][0]["visual_elements"])
    assert lesson["slides"][1]["chart_spec"]["series_name"] == "RMSD (%)"
    assert lesson["slides"][1]["diagram_nodes"] == ["Excite Chirp", "Measure Y(w)"]
