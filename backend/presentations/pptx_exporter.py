"""Deterministic, editable PowerPoint (.pptx) rendering engine powered by python-pptx."""

import io
from pathlib import Path
from typing import Optional

from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.util import Inches, Pt

from ..schemas.lessons import LessonPlan, TeachingSlide
from .themes import SlideThemeSpec, get_theme
from .validator import LayoutValidationReport, validate_deck_layout


SLIDE_W = Inches(13.333)
SLIDE_H = Inches(7.5)


def _set_bg(slide, color: RGBColor) -> None:
    bg = slide.background
    fill = bg.fill
    fill.solid()
    fill.fore_color.rgb = color


def _add_card(slide, left, top, width, height, fill_rgb: RGBColor, border_rgb: RGBColor, rounded: bool = True):
    shape_type = MSO_SHAPE.ROUNDED_RECTANGLE if rounded else MSO_SHAPE.RECTANGLE
    shp = slide.shapes.add_shape(shape_type, left, top, width, height)
    shp.fill.solid()
    shp.fill.fore_color.rgb = fill_rgb
    shp.line.color.rgb = border_rgb
    shp.line.width = Pt(1.0)
    return shp


def _add_textbox(slide, left, top, width, height, text: str, font_name: str, size_pt: int, color: RGBColor, bold: bool = False, align=PP_ALIGN.LEFT):
    tb = slide.shapes.add_textbox(left, top, width, height)
    tf = tb.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = MSO_ANCHOR.TOP
    p = tf.paragraphs[0]
    p.alignment = align
    run = p.add_run()
    run.text = text
    run.font.name = font_name
    run.font.size = Pt(size_pt)
    run.font.bold = bold
    run.font.color.rgb = color
    return tb


def _add_bullets_box(slide, left, top, width, height, bullets: list[str], theme: SlideThemeSpec, font_size: int = 16) -> None:
    tb = slide.shapes.add_textbox(left, top, width, height)
    tf = tb.text_frame
    tf.word_wrap = True
    for idx, b in enumerate(bullets):
        clean_b = str(b or "").lstrip("•–—-* \t").strip()
        if not clean_b:
            continue
        p = tf.paragraphs[0] if idx == 0 else tf.add_paragraph()
        p.space_after = Pt(10)
        p.line_spacing = 1.2
        run = p.add_run()
        run.text = f"•  {clean_b}"
        run.font.name = theme.body_font
        run.font.size = Pt(font_size)
        run.font.color.rgb = theme.body_fg


def _add_chrome(slide, sl: TeachingSlide, total: int, lesson: LessonPlan, theme: SlideThemeSpec, logo_path: Optional[Path]) -> None:
    _set_bg(slide, theme.bg)
    # Top accent header bar
    hdr = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), SLIDE_W, Inches(1.05))
    hdr.fill.solid()
    hdr.fill.fore_color.rgb = theme.header_bg
    hdr.line.fill.background()

    # Thin gold/accent underline
    bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(1.05), SLIDE_W, Inches(0.05))
    bar.fill.solid()
    bar.fill.fore_color.rgb = theme.accent
    bar.line.fill.background()

    _add_textbox(
        slide, Inches(0.6), Inches(0.18), Inches(10.6), Inches(0.75),
        sl.title, theme.title_font, 24, RGBColor(255, 255, 255), bold=True
    )

    if logo_path and logo_path.exists():
        try:
            slide.shapes.add_picture(str(logo_path), Inches(12.25), Inches(0.15), height=Inches(0.72))
        except Exception:
            pass

    # Footer: branding + source page/slide ref + slide number
    src_label = ", ".join(str(p) for p in sl.source_refs) if sl.source_refs else "Course Material"
    footer_txt = f"Anna GARRF AI  |  {lesson.lesson_title[:48]}  |  Source: p./Slide {src_label}"
    _add_textbox(slide, Inches(0.6), Inches(7.05), Inches(10.2), Inches(0.32), footer_txt, theme.body_font, 11, theme.muted_fg)
    _add_textbox(
        slide, Inches(11.3), Inches(7.05), Inches(1.4), Inches(0.32),
        f"{sl.slide_number} / {total}", theme.body_font, 11, theme.muted_fg, bold=True, align=PP_ALIGN.RIGHT
    )


def _render_title_slide(slide, sl: TeachingSlide, lesson: LessonPlan, theme: SlideThemeSpec, logo_path: Optional[Path]) -> None:
    _set_bg(slide, theme.header_bg)
    stripe = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(0.28), SLIDE_H)
    stripe.fill.solid()
    stripe.fill.fore_color.rgb = theme.accent
    stripe.line.fill.background()

    if logo_path and logo_path.exists():
        try:
            slide.shapes.add_picture(str(logo_path), Inches(11.5), Inches(0.55), height=Inches(1.1))
        except Exception:
            pass

    _add_textbox(
        slide, Inches(0.95), Inches(0.85), Inches(9.5), Inches(0.45),
        "ANNA GARRF AI  ·  INTERACTIVE LECTURE PRESENTATION",
        theme.body_font, 13, theme.accent, bold=True,
    )
    _add_textbox(
        slide, Inches(0.95), Inches(1.45), Inches(11.0), Inches(1.75),
        sl.title, theme.title_font, 36, RGBColor(255, 255, 255), bold=True,
    )
    if lesson.learning_objectives:
        card = _add_card(slide, Inches(0.95), Inches(3.55), Inches(11.3), Inches(2.85), RGBColor(255, 255, 255), theme.accent)
        _add_textbox(slide, Inches(1.25), Inches(3.75), Inches(10.5), Inches(0.4), "Key Learning Objectives", theme.title_font, 16, theme.header_bg, bold=True)
        tb = slide.shapes.add_textbox(Inches(1.25), Inches(4.2), Inches(10.5), Inches(2.0))
        tf = tb.text_frame
        tf.word_wrap = True
        for idx, obj in enumerate(lesson.learning_objectives[:4]):
            p = tf.paragraphs[0] if idx == 0 else tf.add_paragraph()
            p.space_after = Pt(6)
            r = p.add_run()
            r.text = f"✓  {obj}"
            r.font.name = theme.body_font
            r.font.size = Pt(15)
            r.font.color.rgb = RGBColor(30, 41, 59)

    _add_textbox(
        slide, Inches(0.95), Inches(6.75), Inches(11.0), Inches(0.4),
        f"Level: {lesson.audience_level.upper()}   |   Estimated Duration: {lesson.estimated_duration_minutes} min",
        theme.body_font, 12, RGBColor(203, 213, 225),
    )


def _render_flowchart_layout(slide, sl: TeachingSlide, theme: SlideThemeSpec) -> None:
    nodes = sl.diagram_nodes or sl.visible_bullets[:4] or [sl.title]
    nodes = nodes[:5]
    n = len(nodes)
    start_x = Inches(0.65)
    total_w = 12.0
    gap = 0.35
    box_w = (total_w - gap * (n - 1)) / max(1, n)

    for i, node_txt in enumerate(nodes):
        left = start_x + Inches(i * (box_w + gap))
        _add_card(slide, left, Inches(1.55), Inches(box_w), Inches(1.85), theme.surface, theme.accent)
        badge = _add_card(slide, left + Inches(0.15), Inches(1.7), Inches(0.45), Inches(0.38), theme.accent, theme.accent)
        _add_textbox(slide, left + Inches(0.15), Inches(1.73), Inches(0.45), Inches(0.35), str(i + 1), theme.title_font, 13, RGBColor(255, 255, 255), bold=True, align=PP_ALIGN.CENTER)
        _add_textbox(slide, left + Inches(0.15), Inches(2.18), Inches(box_w - 0.3), Inches(1.1), node_txt[:95], theme.body_font, 14, theme.body_fg, bold=True)
        if i < n - 1:
            arr = slide.shapes.add_shape(MSO_SHAPE.RIGHT_ARROW, left + Inches(box_w + 0.04), Inches(2.3), Inches(0.27), Inches(0.32))
            arr.fill.solid()
            arr.fill.fore_color.rgb = theme.accent2
            arr.line.fill.background()

    _add_card(slide, Inches(0.65), Inches(3.75), Inches(12.0), Inches(2.95), theme.surface, theme.border)
    _add_textbox(slide, Inches(0.9), Inches(3.92), Inches(11.4), Inches(0.38), "Key Explanations & Practical Context", theme.title_font, 16, theme.accent, bold=True)
    pts = list(sl.visible_bullets)
    if sl.practical_example:
        pts.append(f"Example: {sl.practical_example}")
    _add_bullets_box(slide, Inches(0.9), Inches(4.35), Inches(11.4), Inches(2.2), pts[:4], theme, font_size=15)


def _render_table_layout(slide, sl: TeachingSlide, theme: SlideThemeSpec) -> None:
    if sl.tables and sl.tables[0]:
        rows_data = sl.tables[0]
        n_rows = len(rows_data)
        n_cols = max(len(r) for r in rows_data)
        tbl_shape = slide.shapes.add_table(n_rows, n_cols, Inches(0.65), Inches(1.45), Inches(12.0), Inches(3.3))
        tbl = tbl_shape.table
        for r_idx, row in enumerate(rows_data):
            for c_idx in range(n_cols):
                cell = tbl.cell(r_idx, c_idx)
                cell.text = row[c_idx] if c_idx < len(row) else ""
                if r_idx == 0:
                    cell.fill.solid()
                    cell.fill.fore_color.rgb = theme.header_bg
                for p in cell.text_frame.paragraphs:
                    for run in p.runs:
                        run.font.name = theme.body_font
                        run.font.size = Pt(13)
                        run.font.bold = (r_idx == 0)
                        run.font.color.rgb = RGBColor(255, 255, 255) if r_idx == 0 else theme.body_fg
        if sl.visible_bullets:
            _add_card(slide, Inches(0.65), Inches(4.95), Inches(12.0), Inches(1.85), theme.surface, theme.border)
            _add_bullets_box(slide, Inches(0.9), Inches(5.1), Inches(11.4), Inches(1.55), sl.visible_bullets[:3], theme, font_size=14)
    else:
        _render_two_column_layout(slide, sl, theme)


def _render_math_layout(slide, sl: TeachingSlide, theme: SlideThemeSpec) -> None:
    # Left: Equations callout stack; Right: Step-by-step physical meaning & example
    _add_card(slide, Inches(0.65), Inches(1.45), Inches(5.7), Inches(5.35), theme.eq_bg, theme.accent)
    _add_textbox(slide, Inches(0.9), Inches(1.62), Inches(5.2), Inches(0.4), "Governing Equations & Relations", theme.title_font, 17, theme.accent, bold=True)
    eqs = sl.equations or ["No explicit equations extracted — see physical formulation."]
    y = 2.15
    for idx, eq in enumerate(eqs[:4], 1):
        _add_card(slide, Inches(0.9), Inches(y), Inches(5.2), Inches(0.95), theme.surface, theme.border)
        _add_textbox(slide, Inches(1.08), Inches(y + 0.14), Inches(4.85), Inches(0.75), f"({idx})  {eq}", theme.math_font, 15, theme.title_fg, bold=True)
        y += 1.1

    _add_card(slide, Inches(6.6), Inches(1.45), Inches(6.05), Inches(5.35), theme.surface, theme.border)
    _add_textbox(slide, Inches(6.85), Inches(1.62), Inches(5.5), Inches(0.4), "Physical Interpretation & Steps", theme.title_font, 17, theme.accent2, bold=True)
    pts = list(sl.visible_bullets[:4])
    if sl.practical_example:
        pts.append(f"Applied Example: {sl.practical_example}")
    _add_bullets_box(slide, Inches(6.85), Inches(2.15), Inches(5.5), Inches(4.4), pts, theme, font_size=15)


def _render_chart_layout(slide, sl: TeachingSlide, theme: SlideThemeSpec) -> None:
    if sl.chart_spec and sl.chart_spec.categories and sl.chart_spec.values:
        cd = CategoryChartData()
        cd.categories = sl.chart_spec.categories
        cd.add_series(sl.chart_spec.series_name, sl.chart_spec.values)
        slide.shapes.add_chart(
            XL_CHART_TYPE.COLUMN_CLUSTERED,
            Inches(0.65), Inches(1.45), Inches(7.1), Inches(5.2), cd
        )
        _add_card(slide, Inches(8.0), Inches(1.45), Inches(4.65), Inches(5.2), theme.surface, theme.border)
        _add_textbox(slide, Inches(8.22), Inches(1.65), Inches(4.2), Inches(0.4), "Data Insights", theme.title_font, 17, theme.accent, bold=True)
        _add_bullets_box(slide, Inches(8.22), Inches(2.15), Inches(4.2), Inches(4.2), sl.visible_bullets[:4], theme, font_size=14)
    else:
        _render_two_column_layout(slide, sl, theme)


def _render_two_column_layout(slide, sl: TeachingSlide, theme: SlideThemeSpec) -> None:
    _add_card(slide, Inches(0.65), Inches(1.45), Inches(7.2), Inches(5.35), theme.surface, theme.border)
    _add_textbox(slide, Inches(0.9), Inches(1.65), Inches(6.7), Inches(0.4), "Core Concepts", theme.title_font, 17, theme.accent, bold=True)
    _add_bullets_box(slide, Inches(0.9), Inches(2.18), Inches(6.7), Inches(4.4), sl.visible_bullets, theme, font_size=16)

    _add_card(slide, Inches(8.1), Inches(1.45), Inches(4.55), Inches(5.35), theme.eq_bg, theme.accent2)
    _add_textbox(slide, Inches(8.35), Inches(1.65), Inches(4.05), Inches(0.4), "Application & Check", theme.title_font, 16, theme.accent2, bold=True)
    right_pts: list[str] = []
    if sl.practical_example:
        right_pts.append(f"Example: {sl.practical_example}")
    if sl.equations:
        right_pts.append(f"Formula: {sl.equations[0]}")
    if sl.understanding_question:
        right_pts.append(f"Think & Answer: {sl.understanding_question}")
    if not right_pts:
        right_pts.append(sl.learning_objective or "Connect this concept to real engineering workflows.")
    _add_bullets_box(slide, Inches(8.35), Inches(2.18), Inches(4.05), Inches(4.4), right_pts, theme, font_size=14)


def _render_image_layout(
    slide,
    sl: TeachingSlide,
    theme: SlideThemeSpec,
    img_bytes: bytes,
    caption: str,
) -> None:
    """Render left explanation bullets + right aspect-ratio-preserved extracted figure card."""
    _add_card(slide, Inches(0.65), Inches(1.45), Inches(6.05), Inches(5.35), theme.surface, theme.border)
    _add_textbox(slide, Inches(0.9), Inches(1.65), Inches(5.55), Inches(0.4), "Key Explanations", theme.title_font, 17, theme.accent, bold=True)
    pts = list(sl.visible_bullets[:5])
    if sl.practical_example:
        pts.append(f"Example: {sl.practical_example}")
    _add_bullets_box(slide, Inches(0.9), Inches(2.18), Inches(5.55), Inches(4.4), pts, theme, font_size=15)

    card_l, card_t, card_w, card_h = 6.95, 1.45, 5.7, 5.35
    _add_card(slide, Inches(card_l), Inches(card_t), Inches(card_w), Inches(card_h), RGBColor(255, 255, 255), theme.accent)
    _add_textbox(slide, Inches(card_l + 0.2), Inches(card_t + 0.14), Inches(card_w - 0.4), Inches(0.4), caption[:72] or "Source Figure", theme.title_font, 13, theme.header_bg, bold=True)

    box_w = card_w - 0.5
    box_h = card_h - 0.85
    try:
        from PIL import Image
        with Image.open(io.BytesIO(img_bytes)) as im:
            iw, ih = im.size
        scale = min(box_w / max(1, iw), box_h / max(1, ih))
        draw_w = max(0.5, iw * scale)
        draw_h = max(0.5, ih * scale)
        pic_l = card_l + (card_w - draw_w) / 2.0
        pic_t = card_t + 0.65 + (box_h - draw_h) / 2.0
        slide.shapes.add_picture(io.BytesIO(img_bytes), Inches(pic_l), Inches(pic_t), width=Inches(draw_w), height=Inches(draw_h))
    except Exception:
        slide.shapes.add_picture(io.BytesIO(img_bytes), Inches(card_l + 0.25), Inches(card_t + 0.7), width=Inches(box_w))


def export_lesson_to_pptx(
    lesson: LessonPlan,
    theme_override: Optional[str] = None,
    logo_path: Optional[Path] = None,
    asset_lookup=None,
) -> tuple[bytes, LayoutValidationReport]:
    """Render a validated LessonPlan into an editable widescreen .pptx presentation."""
    report = validate_deck_layout(lesson)
    theme = get_theme(theme_override or lesson.theme)

    prs = Presentation()
    prs.slide_width = SLIDE_W
    prs.slide_height = SLIDE_H
    blank_layout = prs.slide_layouts[6]
    total = len(lesson.slides)

    for sl in lesson.slides:
        slide = prs.slides.add_slide(blank_layout)
        if sl.layout_type == "title_slide":
            _render_title_slide(slide, sl, lesson, theme, logo_path)
        else:
            _add_chrome(slide, sl, total, lesson, theme, logo_path)
            img_payload: tuple[bytes, str] | None = None
            img_cap = ""
            if asset_lookup is not None:
                for ve in sl.visual_elements:
                    if ve.kind == "image" and ve.content:
                        img_payload = asset_lookup(lesson.session_id, lesson.source_doc_id, ve.content)
                        if img_payload:
                            img_cap = ve.caption or ve.title
                            break

            if img_payload and sl.layout_type not in ("comparison_table", "table", "data_chart"):
                _render_image_layout(slide, sl, theme, img_payload[0], img_cap)
            elif sl.layout_type in ("process_flowchart", "architecture_diagram", "timeline"):
                _render_flowchart_layout(slide, sl, theme)
            elif sl.layout_type in ("comparison_table", "table"):
                _render_table_layout(slide, sl, theme)
            elif sl.layout_type in ("mathematical_derivation", "worked_example") or (sl.equations and sl.layout_type != "data_chart"):
                _render_math_layout(slide, sl, theme)
            elif sl.layout_type == "data_chart" or sl.chart_spec:
                _render_chart_layout(slide, sl, theme)
            else:
                _render_two_column_layout(slide, sl, theme)

        # Embed teacher narration into PowerPoint speaker notes
        notes_frame = slide.notes_slide.notes_text_frame
        if notes_frame is not None:
            notes_frame.text = sl.speaker_notes or sl.teacher_narration or ""

    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue(), report
