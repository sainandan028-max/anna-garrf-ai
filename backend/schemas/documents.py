"""Normalized Document IR, chunking, upload, and RAG Q&A schemas."""

from typing import Any, Literal, Optional
from pydantic import BaseModel, Field

from .ai import ModelCapabilities, ProviderConnectionConfig


class BoundingBox(BaseModel):
    x0: float = Field(ge=0.0, le=1.0)
    y0: float = Field(ge=0.0, le=1.0)
    x1: float = Field(ge=0.0, le=1.0)
    y1: float = Field(ge=0.0, le=1.0)


class DocumentTable(BaseModel):
    table_index: int
    page_or_slide: int
    rows: list[list[str]] = Field(default_factory=list)


class DocumentEquation(BaseModel):
    equation_index: int
    page_or_slide: int
    text: str


class DocumentImageInfo(BaseModel):
    image_index: int
    page_or_slide: int
    bbox: Optional[BoundingBox] = None
    width: Optional[float] = None
    height: Optional[float] = None
    kind: Literal["raster", "vector_diagram", "figure_region", "slide_image", "diagram_group"] = "raster"
    caption: str = ""
    asset_id: str = ""
    asset_url: str = ""


class DocumentChartInfo(BaseModel):
    chart_index: int
    page_or_slide: int
    title: str = ""
    chart_type: Literal["bar", "line", "column"] = "column"
    categories: list[str] = Field(default_factory=list)
    series_name: str = "Values"
    values: list[float] = Field(default_factory=list)


class DocumentPageOrSlide(BaseModel):
    number: int
    kind: Literal["pdf_page", "pptx_slide", "docx_section", "text_section"]
    title: str = ""
    text: str = ""
    speaker_notes: str = ""
    headings: list[str] = Field(default_factory=list)
    tables: list[DocumentTable] = Field(default_factory=list)
    equations: list[DocumentEquation] = Field(default_factory=list)
    images: list[DocumentImageInfo] = Field(default_factory=list)
    charts: list[DocumentChartInfo] = Field(default_factory=list)
    diagram_groups: list[list[str]] = Field(default_factory=list)
    slide_render_asset_id: str = ""
    slide_render_url: str = ""
    slide_width_pt: float = 0.0
    slide_height_pt: float = 0.0
    regions: list[dict[str, Any]] = Field(default_factory=list)
    needs_ocr: bool = False


class DocumentIR(BaseModel):
    doc_id: str
    filename: str
    file_type: Literal["pdf", "pptx", "docx", "txt"]
    title: str
    total_pages: int
    checksum: str = ""
    pages: list[DocumentPageOrSlide] = Field(default_factory=list)
    extraction_warnings: list[str] = Field(default_factory=list)


class DocumentChunk(BaseModel):
    chunk_id: str
    doc_id: str
    doc_title: str
    page_or_slide: int
    kind: Literal["text", "table", "equation", "notes"] = "text"
    text: str


class Citation(BaseModel):
    doc_id: str
    doc_title: str
    page_or_slide: int
    kind: str
    snippet: str
    score: float


class UploadResponse(BaseModel):
    session_id: str
    document: DocumentIR
    chunk_count: int


class QARequest(BaseModel):
    session_id: str
    question: str = Field(min_length=1, max_length=2000)
    active_doc_id: Optional[str] = None
    current_page_or_slide: Optional[int] = None
    current_slide_title: Optional[str] = None
    level: Literal["ug", "pg"] = "ug"
    teaching_style: Literal["indian", "international"] = "indian"
    top_k: int = Field(default=6, ge=1, le=15)
    config: Optional[ProviderConnectionConfig] = None
    allow_extractive_fallback: bool = True


class QAResponse(BaseModel):
    session_id: str
    question: str
    answer: str
    citations: list[Citation] = Field(default_factory=list)
    provider_used: str
    mode_used: str
    capabilities: Optional[ModelCapabilities] = None
    evidence_found: bool
    latency_ms: float
    usage: dict[str, Any] = Field(default_factory=dict)
