"""Safe PDF, PPTX, DOCX, and TXT extraction into normalized DocumentIR."""

import hashlib
import io
import os
import re
import uuid
import zipfile
from typing import Literal

from ..schemas.documents import (
    BoundingBox,
    DocumentChartInfo,
    DocumentEquation,
    DocumentIR,
    DocumentImageInfo,
    DocumentPageOrSlide,
    DocumentTable,
)


ALLOWED_EXTENSIONS = {".pdf", ".pptx", ".docx", ".txt"}
MAX_UPLOAD_BYTES = 50 * 1024 * 1024  # 50 MB
MAX_ZIP_ENTRIES = 2000
MAX_ZIP_UNCOMPRESSED_BYTES = 150 * 1024 * 1024  # 150 MB

EQUATION_HINT_RE = re.compile(r"[=∑∫√±×÷≈≠≤≥αβγδεθλμσπωΔΩ∇∂]")
CAPTION_RE = re.compile(r"^(?:Fig(?:ure|\.)?|FIG\.?|Diagram|Chart|Scheme|Plot)\s*([0-9]+(?:\.[0-9]+)*[a-z]?|[IVX]+)?\b[:.\s–—-]*(.*)$", re.IGNORECASE)


class DocumentExtractionError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def sanitize_filename(raw_name: str) -> str:
    base = os.path.basename(raw_name or "document")
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", base).strip("._")
    return cleaned[:120] or "document"


def _validate_zip_bomb(raw_bytes: bytes, ext: str) -> None:
    try:
        with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
            infos = zf.infolist()
            if len(infos) > MAX_ZIP_ENTRIES:
                raise DocumentExtractionError(f"{ext} archive exceeds entry limit ({MAX_ZIP_ENTRIES}).", 400)
            total_size = sum(i.file_size for i in infos)
            if total_size > MAX_ZIP_UNCOMPRESSED_BYTES:
                raise DocumentExtractionError(
                    f"{ext} uncompressed size ({total_size} bytes) exceeds safety limit.", 400
                )
    except zipfile.BadZipFile as exc:
        raise DocumentExtractionError(f"Uploaded {ext} file is not a valid archive.", 400) from exc


def _detect_headings(lines: list[str]) -> list[str]:
    headings: list[str] = []
    for line in lines:
        s = line.strip()
        if 4 <= len(s) <= 95 and not s.endswith("."):
            if re.match(r"^(?:\d+(?:\.\d+)*\.?\s+[A-Z]|CHAPTER\s+\d+|SECTION\s+\d+|[A-Z][A-Z0-9\s\-:]{4,})$", s):
                headings.append(s)
    return headings[:12]


def _detect_equations(lines: list[str], page_num: int) -> list[DocumentEquation]:
    eqs: list[DocumentEquation] = []
    for line in lines:
        s = line.strip()
        if 4 <= len(s) <= 200 and EQUATION_HINT_RE.search(s):
            if any(ch.isdigit() or ch.isalpha() for ch in s):
                eqs.append(DocumentEquation(equation_index=len(eqs) + 1, page_or_slide=page_num, text=s))
    return eqs[:15]


def _merge_boxes(boxes: list[tuple[float, float, float, float]], gap: float = 20.0) -> list[tuple[float, float, float, float]]:
    """Merge overlapping or nearby 2D bounding boxes (used for vector PDF diagrams and multi-part figures)."""
    if not boxes:
        return []
    cur = list(boxes)
    changed = True
    while changed:
        changed = False
        out: list[tuple[float, float, float, float]] = []
        used = [False] * len(cur)
        for i in range(len(cur)):
            if used[i]:
                continue
            x0, y0, x1, y1 = cur[i]
            used[i] = True
            expanded = True
            while expanded:
                expanded = False
                for j in range(len(cur)):
                    if used[j]:
                        continue
                    ax0, ay0, ax1, ay1 = cur[j]
                    if ax0 <= x1 + gap and ax1 >= x0 - gap and ay0 <= y1 + gap and ay1 >= y0 - gap:
                        x0, y0 = min(x0, ax0), min(y0, ay0)
                        x1, y1 = max(x1, ax1), max(y1, ay1)
                        used[j] = True
                        expanded = True
                        changed = True
            out.append((x0, y0, x1, y1))
        cur = out
    return cur


def _extract_pdf_caption_lines(page) -> list[tuple[str, tuple[float, float, float, float]]]:
    """Group extracted words into visual lines and return figure/diagram caption boxes."""
    try:
        words = page.extract_words(keep_blank_chars=False) or []
    except Exception:
        return []
    lines: list[dict] = []
    for wd in sorted(words, key=lambda x: (round(float(x.get("top", 0)) / 4.0), float(x.get("x0", 0)))):
        txt = str(wd.get("text", "")).strip()
        if not txt:
            continue
        x0 = float(wd.get("x0", 0))
        top = float(wd.get("top", 0))
        x1 = float(wd.get("x1", x0))
        bot = float(wd.get("bottom", top))
        if lines and abs(top - lines[-1]["top"]) <= 5.5 and x0 <= lines[-1]["x1"] + 36.0:
            ln = lines[-1]
            ln["texts"].append(txt)
            ln["x0"] = min(ln["x0"], x0)
            ln["top"] = min(ln["top"], top)
            ln["x1"] = max(ln["x1"], x1)
            ln["bot"] = max(ln["bot"], bot)
        else:
            lines.append({"texts": [txt], "x0": x0, "top": top, "x1": x1, "bot": bot})

    captions: list[tuple[str, tuple[float, float, float, float]]] = []
    for ln in lines:
        joined = " ".join(ln["texts"]).strip()
        if CAPTION_RE.match(joined) and 5 <= len(joined) <= 220:
            captions.append((joined, (ln["x0"], ln["top"], ln["x1"], ln["bot"])))
    return captions


def _collect_pdf_vector_regions(page, w: float, h: float) -> list[tuple[float, float, float, float]]:
    """Cluster non-trivial PDF vector drawing primitives into candidate figure boxes."""
    primitives: list[tuple[float, float, float, float]] = []
    for coll in (getattr(page, "rects", None) or [], getattr(page, "curves", None) or [], getattr(page, "lines", None) or []):
        for g in coll:
            try:
                gx0 = float(g.get("x0", 0))
                gy0 = float(g.get("top", 0))
                gx1 = float(g.get("x1", 0))
                gy1 = float(g.get("bottom", 0))
            except Exception:
                continue
            gw = abs(gx1 - gx0)
            gh = abs(gy1 - gy0)
            # Ignore full-width horizontal divider rules, page border boxes, and invisible dots
            if gw < 3.0 and gh < 3.0:
                continue
            if gw > w * 0.88 and gh < 4.5:
                continue
            if gw > w * 0.92 and gh > h * 0.92:
                continue
            primitives.append((min(gx0, gx1), min(gy0, gy1), max(gx0, gx1), max(gy0, gy1)))

    merged = _merge_boxes(primitives, gap=22.0)
    return [b for b in merged if (b[2] - b[0]) >= 50.0 and (b[3] - b[1]) >= 40.0]


def _render_pdf_region_crops(
    raw_bytes: bytes,
    page_regions: dict[int, list[tuple[str, tuple[float, float, float, float]]]],
) -> dict[str, tuple[bytes, str]]:
    """Render crisp PNG crops of complete PDF figure regions when pypdfium2 + Pillow are available."""
    if not page_regions:
        return {}
    try:
        import pypdfium2 as pdfium  # type: ignore
        from PIL import Image
    except Exception:
        return {}

    assets: dict[str, tuple[bytes, str]] = {}
    pdf_doc = None
    try:
        pdf_doc = pdfium.PdfDocument(raw_bytes)
        scale = 2.0
        for pno, items in page_regions.items():
            if pno < 1 or pno > len(pdf_doc) or not items:
                continue
            page = pdf_doc[pno - 1]
            pw, ph = page.get_size()
            bmp = page.render(scale=scale)
            pil_img: Image.Image = bmp.to_pil()
            iw, ih = pil_img.size
            sx = iw / max(1.0, float(pw))
            sy = ih / max(1.0, float(ph))
            for aid, (nx0, ny0, nx1, ny1) in items:
                px0 = max(0, int(round(nx0 * pw * sx)))
                py0 = max(0, int(round(ny0 * ph * sy)))
                px1 = min(iw, int(round(nx1 * pw * sx)))
                py1 = min(ih, int(round(ny1 * ph * sy)))
                if (px1 - px0) >= 24 and (py1 - py0) >= 24:
                    crop = pil_img.crop((px0, py0, px1, py1))
                    buf = io.BytesIO()
                    crop.save(buf, format="PNG")
                    assets[aid] = (buf.getvalue(), "image/png")
            page.close()
    except Exception:
        return assets
    finally:
        if pdf_doc is not None:
            try:
                pdf_doc.close()
            except Exception:
                pass
    return assets


def _is_meaningful_table(norm_rows: list[list[str]]) -> bool:
    """Reject empty border grids, single-column boxes, and bordered prose/code frames."""
    if len(norm_rows) < 2:
        return False
    max_cols = max((len(r) for r in norm_rows), default=0)
    if max_cols < 2:
        return False
    active_cols = sum(
        1 for ci in range(max_cols)
        if any(ci < len(r) and bool((r[ci] or "").strip()) for r in norm_rows)
    )
    if active_cols < 2:
        return False
    rows_with_two_plus = sum(
        1 for r in norm_rows if sum(1 for c in r if (c or "").strip()) >= 2
    )
    if rows_with_two_plus < 2:
        return False
    total_cells = sum(max(1, len(r)) for r in norm_rows)
    filled_cells = sum(1 for r in norm_rows for c in r if (c or "").strip())
    if filled_cells / max(1, total_cells) < 0.35:
        return False
    # Reject single huge prose/code cells masquerading as a 2-column table
    avg_len = sum(len((c or "").strip()) for r in norm_rows for c in r if (c or "").strip()) / max(1, filled_cells)
    if max_cols == 2 and len(norm_rows) == 2 and avg_len > 90:
        return False
    return True


def _pick_pdf_title(headings: list[str], lines: list[str], page_idx: int) -> str:
    """Pick a meaningful page title, skipping bare page numbers and punctuation."""
    for h in headings:
        if re.search(r"[A-Za-z]{2,}", h):
            return h[:90]
    for ln in lines:
        s = re.sub(r"\s+", " ", ln).strip(" •–—-:\t")
        if len(s) >= 4 and re.search(r"[A-Za-z]{2,}", s) and not re.match(r"^(?:page|slide)\s*\d+$", s, re.I):
            return s[:90]
    return f"Page {page_idx}"


def _extract_pdf(raw_bytes: bytes, filename: str, doc_id: str) -> tuple[DocumentIR, dict[str, tuple[bytes, str]]]:
    import pdfplumber

    pages: list[DocumentPageOrSlide] = []
    warnings: list[str] = []
    pending_crops: dict[int, list[tuple[str, tuple[float, float, float, float]]]] = {}
    try:
        with pdfplumber.open(io.BytesIO(raw_bytes)) as pdf:
            for idx, page in enumerate(pdf.pages, 1):
                w = float(page.width or 1.0)
                h = float(page.height or 1.0)
                text = (page.extract_text() or "").strip()
                lines = [ln for ln in text.splitlines() if ln.strip()]
                headings = _detect_headings(lines)
                equations = _detect_equations(lines, idx)

                tables: list[DocumentTable] = []
                try:
                    raw_tables = page.extract_tables() or []
                    for tbl in raw_tables:
                        norm_rows = [
                            [(cell or "").strip() for cell in row]
                            for row in tbl
                            if row and any((c or "").strip() for c in row)
                        ]
                        if _is_meaningful_table(norm_rows):
                            tables.append(DocumentTable(table_index=len(tables) + 1, page_or_slide=idx, rows=norm_rows))
                except Exception:
                    warnings.append(f"Table extraction failed on page {idx}.")

                raster_boxes: list[tuple[float, float, float, float]] = []
                for im in (page.images or []):
                    try:
                        rx0, ry0 = float(im.get("x0", 0)), float(im.get("top", 0))
                        rx1, ry1 = float(im.get("x1", w)), float(im.get("bottom", h))
                        if (rx1 - rx0) >= 28.0 and (ry1 - ry0) >= 24.0:
                            raster_boxes.append((rx0, ry0, rx1, ry1))
                    except Exception:
                        continue

                vector_boxes = _collect_pdf_vector_regions(page, w, h)
                all_visual_boxes = _merge_boxes(raster_boxes + vector_boxes, gap=14.0)
                captions = _extract_pdf_caption_lines(page)

                images: list[DocumentImageInfo] = []
                used_boxes: set[int] = set()

                def _register_visual(box: tuple[float, float, float, float], vkind: str, caption_txt: str) -> None:
                    pad = 12.0
                    bx0 = max(0.0, box[0] - pad)
                    by0 = max(0.0, box[1] - pad)
                    bx1 = min(w, box[2] + pad)
                    by1 = min(h, box[3] + pad)
                    nbox = (bx0 / w, by0 / h, bx1 / w, by1 / h)
                    im_idx = len(images) + 1
                    aid = f"p{idx}_fig{im_idx}"
                    pending_crops.setdefault(idx, []).append((aid, nbox))
                    images.append(
                        DocumentImageInfo(
                            image_index=im_idx,
                            page_or_slide=idx,
                            bbox=BoundingBox(
                                x0=max(0.0, min(1.0, nbox[0])),
                                y0=max(0.0, min(1.0, nbox[1])),
                                x1=max(0.0, min(1.0, nbox[2])),
                                y1=max(0.0, min(1.0, nbox[3])),
                            ),
                            width=round(bx1 - bx0, 1),
                            height=round(by1 - by0, 1),
                            kind=vkind,  # type: ignore[arg-type]
                            caption=caption_txt,
                            asset_id=aid,
                        )
                    )

                for cap_txt, cap_box in captions:
                    best_i = -1
                    best_dist = 1e9
                    for bi, vbox in enumerate(all_visual_boxes):
                        if bi in used_boxes:
                            continue
                        # Prefer visuals directly above caption, or close below it, in overlapping horizontal band
                        horiz_overlap = min(cap_box[2], vbox[2]) - max(cap_box[0], vbox[0])
                        if horiz_overlap < -w * 0.2:
                            continue
                        dist = abs(cap_box[1] - vbox[3]) if vbox[3] <= cap_box[1] + 24 else abs(vbox[1] - cap_box[3]) + 40
                        if dist < best_dist and dist < h * 0.55:
                            best_dist = dist
                            best_i = bi
                    if best_i >= 0:
                        used_boxes.add(best_i)
                        vb = all_visual_boxes[best_i]
                        # Include complete visual region + caption so figure labels/captions aren't cut off
                        combined = (
                            min(vb[0], cap_box[0]),
                            min(vb[1], cap_box[1]),
                            max(vb[2], cap_box[2]),
                            max(vb[3], cap_box[3]),
                        )
                        is_vec = any(abs(r[0] - vb[0]) < 8 and abs(r[1] - vb[1]) < 8 for r in vector_boxes) and not any(
                            r[0] >= vb[0] - 8 and r[2] <= vb[2] + 8 for r in raster_boxes
                        )
                        _register_visual(combined, "vector_diagram" if is_vec else "figure_region", cap_txt)
                    else:
                        # Caption detected without separate image/vector cluster: capture probable figure band above caption
                        est_top = max(h * 0.05, cap_box[1] - h * 0.34)
                        est_box = (max(w * 0.04, cap_box[0] - 24), est_top, min(w * 0.96, max(cap_box[2] + 24, w * 0.52 if cap_box[2] < w * 0.55 else w * 0.95)), cap_box[3])
                        _register_visual(est_box, "figure_region", cap_txt)

                for bi, vb in enumerate(all_visual_boxes):
                    if bi in used_boxes:
                        continue
                    is_vec = any(abs(r[0] - vb[0]) < 8 and abs(r[1] - vb[1]) < 8 for r in vector_boxes) and not raster_boxes
                    _register_visual(vb, "vector_diagram" if is_vec else "raster", f"Figure / Diagram (Page {idx})")

                # When figure regions are detected, filter out rotated axis/tick noise inside graphic boxes
                # so slide titles and teaching bullets stay focused on prose, equations, and figure captions.
                if all_visual_boxes:
                    try:
                        words = page.extract_words(keep_blank_chars=False) or []
                        prose_lines: list[dict] = []
                        for wd in sorted(words, key=lambda x: (round(float(x.get("top", 0)) / 4.0), float(x.get("x0", 0)))):
                            if wd.get("upright") is False:
                                continue
                            wt = str(wd.get("text", "")).strip()
                            if not wt:
                                continue
                            wx0 = float(wd.get("x0", 0))
                            wtop = float(wd.get("top", 0))
                            wx1 = float(wd.get("x1", wx0))
                            wbot = float(wd.get("bottom", wtop))
                            wcx = (wx0 + wx1) / 2.0
                            wcy = (wtop + wbot) / 2.0
                            in_fig = any(
                                (fb[0] - 28.0) <= wcx <= (fb[2] + 18.0) and (fb[1] - 8.0) <= wcy <= (fb[3] + 22.0)
                                for fb in all_visual_boxes
                            )
                            if prose_lines and abs(wtop - prose_lines[-1]["top"]) <= 5.5 and wx0 <= prose_lines[-1]["x1"] + 36.0:
                                ln = prose_lines[-1]
                                ln["texts"].append(wt)
                                ln["x1"] = max(ln["x1"], wx1)
                                ln["in_fig"] = ln["in_fig"] and in_fig
                            else:
                                prose_lines.append({"texts": [wt], "top": wtop, "x1": wx1, "in_fig": in_fig})
                        filtered = [
                            " ".join(ln["texts"]).strip()
                            for ln in prose_lines
                            if not ln["in_fig"] or CAPTION_RE.match(" ".join(ln["texts"]).strip())
                        ]
                        clean_prose = "\n".join(x for x in filtered if x).strip()
                        if len(clean_prose) >= 30:
                            text = clean_prose
                            lines = [ln for ln in text.splitlines() if ln.strip()]
                            headings = _detect_headings(lines)
                            equations = _detect_equations(lines, idx)
                    except Exception:
                        pass

                needs_ocr = len(text) < 20 and len(images) > 0
                if needs_ocr:
                    warnings.append(f"Page {idx} appears scanned/image-only (OCR needed for full text).")

                title = _pick_pdf_title(headings, lines, idx)
                pages.append(
                    DocumentPageOrSlide(
                        number=idx,
                        kind="pdf_page",
                        title=title,
                        text=text,
                        headings=headings,
                        tables=tables,
                        equations=equations,
                        images=images,
                        needs_ocr=needs_ocr,
                    )
                )
    except Exception as exc:
        raise DocumentExtractionError(f"Failed to parse PDF '{filename}': {exc}", 400) from exc

    assets = _render_pdf_region_crops(raw_bytes, pending_crops)
    doc_title = pages[0].title if pages and pages[0].title else os.path.splitext(filename)[0]
    return (
        DocumentIR(
            doc_id=doc_id,
            filename=filename,
            file_type="pdf",
            title=doc_title,
            total_pages=len(pages),
            pages=pages,
            extraction_warnings=warnings,
        ),
        assets,
    )


def _extract_pptx(raw_bytes: bytes, filename: str, doc_id: str) -> tuple[DocumentIR, dict[str, tuple[bytes, str]]]:
    from pptx import Presentation

    _validate_zip_bomb(raw_bytes, ".pptx")
    try:
        prs = Presentation(io.BytesIO(raw_bytes))
    except Exception as exc:
        raise DocumentExtractionError(f"Failed to parse PPTX '{filename}': {exc}", 400) from exc

    slide_w = float(prs.slide_width or 1)
    slide_h = float(prs.slide_height or 1)
    slides: list[DocumentPageOrSlide] = []
    assets: dict[str, tuple[bytes, str]] = {}

    rendered_pngs: dict[int, bytes] = {}
    regions_by_slide: dict[int, list[dict]] = {}
    render_warnings: list[str] = []
    try:
        from .pptx_renderer import render_pptx_slides

        rendered_pngs, regions_by_slide, renderer_used = render_pptx_slides(raw_bytes)
        if renderer_used != "libreoffice_pdfium":
            render_warnings.append(
                "Rendered PPTX slides with built-in OOXML vector/image/chart engine "
                "(PowerPoint animations, embedded audio/video, and proprietary custom fonts fall back cleanly)."
            )
    except Exception as exc:
        render_warnings.append(f"PPTX visual slide rendering fell back to structured mode: {exc}")

    for idx, slide in enumerate(prs.slides, 1):
        title_txt = ""
        if slide.shapes.title and slide.shapes.title.has_text_frame:
            title_txt = slide.shapes.title.text_frame.text.strip()

        body_parts: list[str] = []
        tables: list[DocumentTable] = []
        images: list[DocumentImageInfo] = []
        charts: list[DocumentChartInfo] = []
        diagram_groups: list[list[str]] = []

        def _walk_shapes(shape_iter, group_texts: list[str] | None = None) -> None:
            for shape in shape_iter:
                stype = getattr(shape, "shape_type", None)
                if stype == 6 and hasattr(shape, "shapes"):
                    sub_texts: list[str] = []
                    _walk_shapes(shape.shapes, sub_texts)
                    if len(sub_texts) >= 2:
                        diagram_groups.append(sub_texts[:8])
                    continue

                if getattr(shape, "has_text_frame", False):
                    t = shape.text_frame.text.strip()
                    if t and t != title_txt:
                        body_parts.append(t)
                        if group_texts is not None:
                            group_texts.append(t[:80])

                if getattr(shape, "has_table", False):
                    rows = [[cell.text.strip() for cell in row.cells] for row in shape.table.rows]
                    if rows:
                        tables.append(DocumentTable(table_index=len(tables) + 1, page_or_slide=idx, rows=rows))

                if getattr(shape, "has_chart", False):
                    try:
                        ch = shape.chart
                        ch_title = ""
                        if getattr(ch, "has_title", False) and ch.chart_title.has_text_frame:
                            ch_title = ch.chart_title.text_frame.text.strip()
                        plot = ch.plots[0] if ch.plots else None
                        if plot and plot.series:
                            cats = [str(c.label) for c in (plot.categories or [])][:10]
                            ser = plot.series[0]
                            vals = [float(v) if v is not None else 0.0 for v in ser.values][:10]
                            if cats and vals:
                                charts.append(
                                    DocumentChartInfo(
                                        chart_index=len(charts) + 1,
                                        page_or_slide=idx,
                                        title=ch_title or f"Slide {idx} Chart",
                                        chart_type="line" if "LINE" in str(ch.chart_type).upper() else "column",
                                        categories=cats[:len(vals)],
                                        series_name=str(getattr(ser, "name", "Values") or "Values"),
                                        values=vals[:len(cats)],
                                    )
                                )
                    except Exception:
                        pass

                if stype == 13:
                    try:
                        bbox = BoundingBox(
                            x0=max(0.0, min(1.0, float(shape.left) / slide_w)),
                            y0=max(0.0, min(1.0, float(shape.top) / slide_h)),
                            x1=max(0.0, min(1.0, float(shape.left + shape.width) / slide_w)),
                            y1=max(0.0, min(1.0, float(shape.top + shape.height) / slide_h)),
                        )
                    except Exception:
                        bbox = None
                    im_idx = len(images) + 1
                    aid = f"s{idx}_img{im_idx}"
                    try:
                        img_obj = shape.image
                        blob = img_obj.blob
                        mime = img_obj.content_type or "image/png"
                        if blob and len(blob) > 32:
                            assets[aid] = (blob, mime)
                    except Exception:
                        aid = ""
                    images.append(
                        DocumentImageInfo(
                            image_index=im_idx,
                            page_or_slide=idx,
                            bbox=bbox,
                            width=round(float(getattr(shape, "width", 0) or 0) / 9525.0, 1),
                            height=round(float(getattr(shape, "height", 0) or 0) / 9525.0, 1),
                            kind="slide_image",
                            caption=title_txt or f"Slide {idx} Image {im_idx}",
                            asset_id=aid,
                        )
                    )

        _walk_shapes(slide.shapes)

        if not title_txt and body_parts:
            first_cand = re.sub(r"\s+", " ", body_parts[0].splitlines()[0]).strip()
            if 2 <= len(first_cand) <= 120:
                title_txt = first_cand

        notes_txt = ""
        try:
            if slide.has_notes_slide and slide.notes_slide.notes_text_frame:
                notes_txt = slide.notes_slide.notes_text_frame.text.strip()
        except Exception:
            notes_txt = ""

        render_aid = ""
        if idx in rendered_pngs and len(rendered_pngs[idx]) > 64:
            render_aid = f"s{idx}_render"
            assets[render_aid] = (rendered_pngs[idx], "image/png")

        full_slide_text = "\n".join([p for p in ([title_txt] + body_parts) if p])
        lines = [ln for ln in full_slide_text.splitlines() if ln.strip()]
        slides.append(
            DocumentPageOrSlide(
                number=idx,
                kind="pptx_slide",
                title=title_txt or f"Slide {idx}",
                text=full_slide_text,
                speaker_notes=notes_txt,
                headings=[title_txt] if title_txt else [],
                tables=tables,
                equations=_detect_equations(lines, idx),
                images=images,
                charts=charts,
                diagram_groups=diagram_groups,
                slide_render_asset_id=render_aid,
                slide_width_pt=round(slide_w / 12700.0, 1),
                slide_height_pt=round(slide_h / 12700.0, 1),
                regions=regions_by_slide.get(idx, []),
            )
        )

    doc_title = slides[0].title if slides and slides[0].title else os.path.splitext(filename)[0]
    return (
        DocumentIR(
            doc_id=doc_id,
            filename=filename,
            file_type="pptx",
            title=doc_title,
            total_pages=len(slides),
            pages=slides,
            extraction_warnings=render_warnings,
        ),
        assets,
    )


def _extract_docx(raw_bytes: bytes, filename: str, doc_id: str) -> DocumentIR:
    from docx import Document

    _validate_zip_bomb(raw_bytes, ".docx")
    try:
        doc = Document(io.BytesIO(raw_bytes))
    except Exception as exc:
        raise DocumentExtractionError(f"Failed to parse DOCX '{filename}': {exc}", 400) from exc

    paras = [p.text.strip() for p in doc.paragraphs if p.text and p.text.strip()]
    tables: list[DocumentTable] = []
    for t_idx, tbl in enumerate(doc.tables, 1):
        rows = [[c.text.strip() for c in r.cells] for r in tbl.rows]
        tables.append(DocumentTable(table_index=t_idx, page_or_slide=1, rows=rows))

    # Group paragraphs into virtual sections (~12 paragraphs per section)
    pages: list[DocumentPageOrSlide] = []
    step = 12
    for idx, start in enumerate(range(0, max(1, len(paras)), step), 1):
        chunk = paras[start : start + step]
        text = "\n".join(chunk)
        pages.append(
            DocumentPageOrSlide(
                number=idx,
                kind="docx_section",
                title=chunk[0][:80] if chunk else f"Section {idx}",
                text=text,
                headings=_detect_headings(chunk),
                tables=tables if idx == 1 else [],
                equations=_detect_equations(chunk, idx),
            )
        )

    return DocumentIR(
        doc_id=doc_id,
        filename=filename,
        file_type="docx",
        title=os.path.splitext(filename)[0],
        total_pages=len(pages),
        pages=pages,
    )


def _extract_txt(raw_bytes: bytes, filename: str, doc_id: str) -> DocumentIR:
    text = raw_bytes.decode("utf-8", errors="replace").strip()
    lines = [ln for ln in text.splitlines() if ln.strip()]
    return DocumentIR(
        doc_id=doc_id,
        filename=filename,
        file_type="txt",
        title=os.path.splitext(filename)[0],
        total_pages=1,
        pages=[
            DocumentPageOrSlide(
                number=1,
                kind="text_section",
                title=lines[0][:80] if lines else filename,
                text=text,
                headings=_detect_headings(lines),
                equations=_detect_equations(lines, 1),
            )
        ],
    )


def extract_document_with_assets(
    raw_bytes: bytes, raw_filename: str
) -> tuple[DocumentIR, dict[str, tuple[bytes, str]]]:
    """Validate and extract PDF, PPTX, DOCX, or TXT into DocumentIR plus extracted binary visuals."""
    filename = sanitize_filename(raw_filename)
    ext = os.path.splitext(filename)[1].lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise DocumentExtractionError(
            f"Unsupported file type '{ext}'. Allowed: {', '.join(sorted(ALLOWED_EXTENSIONS))}",
            400,
        )
    if not raw_bytes:
        raise DocumentExtractionError("Uploaded file is empty.", 400)
    if len(raw_bytes) > MAX_UPLOAD_BYTES:
        raise DocumentExtractionError(
            f"File exceeds maximum size limit ({MAX_UPLOAD_BYTES // (1024 * 1024)} MB).",
            413,
        )

    doc_id = str(uuid.uuid4())[:12]
    checksum = hashlib.sha256(raw_bytes).hexdigest()
    assets: dict[str, tuple[bytes, str]] = {}
    if ext == ".pdf":
        ir, assets = _extract_pdf(raw_bytes, filename, doc_id)
    elif ext == ".pptx":
        ir, assets = _extract_pptx(raw_bytes, filename, doc_id)
    elif ext == ".docx":
        ir = _extract_docx(raw_bytes, filename, doc_id)
    else:
        ir = _extract_txt(raw_bytes, filename, doc_id)
    ir.checksum = checksum
    return ir, assets


def extract_document(raw_bytes: bytes, raw_filename: str) -> DocumentIR:
    """Validate and extract PDF, PPTX, DOCX, or TXT into a normalized DocumentIR."""
    ir, _ = extract_document_with_assets(raw_bytes, raw_filename)
    return ir
