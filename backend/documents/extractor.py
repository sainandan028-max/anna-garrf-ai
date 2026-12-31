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


def _extract_pdf(raw_bytes: bytes, filename: str, doc_id: str) -> DocumentIR:
    import pdfplumber

    pages: list[DocumentPageOrSlide] = []
    warnings: list[str] = []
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
                    for t_idx, tbl in enumerate(raw_tables, 1):
                        norm_rows = [
                            [(cell or "").strip() for cell in row]
                            for row in tbl
                            if row and any((c or "").strip() for c in row)
                        ]
                        if norm_rows:
                            tables.append(DocumentTable(table_index=t_idx, page_or_slide=idx, rows=norm_rows))
                except Exception:
                    warnings.append(f"Table extraction failed on page {idx}.")

                images: list[DocumentImageInfo] = []
                for im_idx, im in enumerate(page.images or [], 1):
                    try:
                        bbox = BoundingBox(
                            x0=max(0.0, min(1.0, float(im.get("x0", 0)) / w)),
                            y0=max(0.0, min(1.0, float(im.get("top", 0)) / h)),
                            x1=max(0.0, min(1.0, float(im.get("x1", w)) / w)),
                            y1=max(0.0, min(1.0, float(im.get("bottom", h)) / h)),
                        )
                    except Exception:
                        bbox = None
                    images.append(
                        DocumentImageInfo(
                            image_index=im_idx,
                            page_or_slide=idx,
                            bbox=bbox,
                            width=float(im.get("width", 0) or 0),
                            height=float(im.get("height", 0) or 0),
                        )
                    )

                needs_ocr = len(text) < 20 and len(images) > 0
                if needs_ocr:
                    warnings.append(f"Page {idx} appears scanned/image-only (OCR needed for full text).")

                title = headings[0] if headings else (lines[0][:80] if lines else f"Page {idx}")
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

    doc_title = pages[0].title if pages and pages[0].title else os.path.splitext(filename)[0]
    return DocumentIR(
        doc_id=doc_id,
        filename=filename,
        file_type="pdf",
        title=doc_title,
        total_pages=len(pages),
        pages=pages,
        extraction_warnings=warnings,
    )


def _extract_pptx(raw_bytes: bytes, filename: str, doc_id: str) -> DocumentIR:
    from pptx import Presentation

    _validate_zip_bomb(raw_bytes, ".pptx")
    try:
        prs = Presentation(io.BytesIO(raw_bytes))
    except Exception as exc:
        raise DocumentExtractionError(f"Failed to parse PPTX '{filename}': {exc}", 400) from exc

    slide_w = float(prs.slide_width or 1)
    slide_h = float(prs.slide_height or 1)
    slides: list[DocumentPageOrSlide] = []

    for idx, slide in enumerate(prs.slides, 1):
        title_txt = ""
        if slide.shapes.title and slide.shapes.title.has_text_frame:
            title_txt = slide.shapes.title.text_frame.text.strip()

        body_parts: list[str] = []
        tables: list[DocumentTable] = []
        images: list[DocumentImageInfo] = []

        for shape in slide.shapes:
            if shape.has_text_frame:
                t = shape.text_frame.text.strip()
                if t and t != title_txt:
                    body_parts.append(t)
            if shape.has_table:
                rows = [
                    [cell.text.strip() for cell in row.cells]
                    for row in shape.table.rows
                ]
                tables.append(DocumentTable(table_index=len(tables) + 1, page_or_slide=idx, rows=rows))
            # Picture shape (type 13)
            if getattr(shape, "shape_type", None) == 13:
                try:
                    bbox = BoundingBox(
                        x0=max(0.0, min(1.0, float(shape.left) / slide_w)),
                        y0=max(0.0, min(1.0, float(shape.top) / slide_h)),
                        x1=max(0.0, min(1.0, float(shape.left + shape.width) / slide_w)),
                        y1=max(0.0, min(1.0, float(shape.top + shape.height) / slide_h)),
                    )
                except Exception:
                    bbox = None
                images.append(DocumentImageInfo(image_index=len(images) + 1, page_or_slide=idx, bbox=bbox))

        notes_txt = ""
        try:
            if slide.has_notes_slide and slide.notes_slide.notes_text_frame:
                notes_txt = slide.notes_slide.notes_text_frame.text.strip()
        except Exception:
            notes_txt = ""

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
            )
        )

    doc_title = slides[0].title if slides and slides[0].title else os.path.splitext(filename)[0]
    return DocumentIR(
        doc_id=doc_id,
        filename=filename,
        file_type="pptx",
        title=doc_title,
        total_pages=len(slides),
        pages=slides,
        extraction_warnings=[],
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


def extract_document(raw_bytes: bytes, raw_filename: str) -> DocumentIR:
    """Validate and extract PDF, PPTX, DOCX, or TXT into a normalized DocumentIR."""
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
    if ext == ".pdf":
        doc_ir = _extract_pdf(raw_bytes, filename, doc_id)
    elif ext == ".pptx":
        doc_ir = _extract_pptx(raw_bytes, filename, doc_id)
    elif ext == ".docx":
        doc_ir = _extract_docx(raw_bytes, filename, doc_id)
    else:
        doc_ir = _extract_txt(raw_bytes, filename, doc_id)
    doc_ir.content_checksum = checksum
    return doc_ir
