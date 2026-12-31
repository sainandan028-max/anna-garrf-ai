"""Shared validated schema for intelligent lesson plans, slides, teaching actions, and background jobs."""

from typing import Any, Literal, Optional
from pydantic import BaseModel, Field

from .ai import ProviderConnectionConfig
from .documents import BoundingBox


LayoutType = Literal[
    "title_slide",
    "section_divider",
    "learning_objectives",
    "concept_intro",
    "definition_card",
    "two_column",
    "comparison_table",
    "process_flowchart",
    "architecture_diagram",
    "timeline",
    "mathematical_derivation",
    "worked_example",
    "image_explanation",
    "research_findings",
    "data_chart",
    "table",
    "case_study",
    "summary",
    "quiz",
    "references",
]

AvatarPose = Literal[
    "welcome",
    "idle",
    "speak",
    "explain",
    "point",
    "emphasize",
    "listen",
    "think",
    "appreciate",
    "wait",
]

ThemeName = Literal[
    "garrf_institutional",
    "modern_academic",
    "engineering_technical",
    "dark_classroom",
    "minimal_professional",
]

PreparationStrategy = Literal["quick_start", "balanced", "fully_prepared"]


class VisualElement(BaseModel):
    element_id: str
    kind: Literal["heading", "bullet", "equation", "table", "chart", "diagram", "image", "callout", "quiz_option"]
    title: str = ""
    content: str = ""
    rows: list[list[str]] = Field(default_factory=list)
    bbox: Optional[BoundingBox] = None
    asset_url: str = ""
    caption: str = ""
    page_or_slide: Optional[int] = None


class PointerTarget(BaseModel):
    target_element_id: str
    label: str = ""
    bbox: Optional[BoundingBox] = None


class TeachingAction(BaseModel):
    action_type: Literal["speak", "point", "highlight", "pose", "reveal", "pause", "question", "transition"]
    target_element_id: Optional[str] = None
    pose: AvatarPose = "explain"
    pause_ms: int = Field(default=250, ge=0, le=5000)
    caption: str = ""


class NarrationSegment(BaseModel):
    segment_id: str
    spoken_text: str
    board_note: str = ""
    board_action: Literal["heading", "write_note", "equation_step", "example", "diagram", "callout", "hold", "none"] = "write_note"
    pointer_surface: Literal["board", "slide", "none"] = "board"
    target_element_id: Optional[str] = None
    bbox: Optional[BoundingBox] = None
    pose: AvatarPose = "explain"
    pause_ms: int = Field(default=250, ge=0, le=5000)


class ChartSpec(BaseModel):
    title: str = ""
    chart_type: Literal["bar", "line", "column"] = "column"
    categories: list[str] = Field(default_factory=list)
    series_name: str = "Values"
    values: list[float] = Field(default_factory=list)


class TeachingSlide(BaseModel):
    slide_id: str
    slide_number: int = Field(ge=1)
    title: str
    learning_objective: str = ""
    source_refs: list[int] = Field(default_factory=list)
    layout_type: LayoutType = "concept_intro"
    design_notes: str = ""
    visible_bullets: list[str] = Field(default_factory=list)
    visual_elements: list[VisualElement] = Field(default_factory=list)
    equations: list[str] = Field(default_factory=list)
    tables: list[list[list[str]]] = Field(default_factory=list)
    chart_spec: Optional[ChartSpec] = None
    diagram_nodes: list[str] = Field(default_factory=list)
    speaker_notes: str = ""
    teacher_narration: str = ""
    narration_segments: list[NarrationSegment] = Field(default_factory=list)
    teaching_actions: list[TeachingAction] = Field(default_factory=list)
    pointer_targets: list[PointerTarget] = Field(default_factory=list)
    practical_example: str = ""
    understanding_question: str = ""
    transition_text: str = ""
    estimated_seconds: int = Field(default=45, ge=10, le=600)
    preserved_original: bool = False
    slide_render_url: str = ""


class ChapterPlan(BaseModel):
    chapter_id: str
    title: str
    prerequisites: list[str] = Field(default_factory=list)
    learning_objectives: list[str] = Field(default_factory=list)
    slide_numbers: list[int] = Field(default_factory=list)


class LessonPlan(BaseModel):
    model_config = {"protected_namespaces": ()}
    lesson_id: str
    session_id: str
    source_doc_id: str
    source_filename: str = ""
    source_file_type: str = ""
    doc_checksum: str = ""
    workflow: Literal["pdf_to_ppt", "pptx_teaching"]
    generation_mode: Literal["ai_generated", "structured_fallback", "preserved_pptx"] = "structured_fallback"
    lesson_title: str
    audience_level: Literal["school", "ug", "pg", "research"] = "ug"
    teaching_style: Literal["indian", "international"] = "indian"
    theme: ThemeName = "garrf_institutional"
    custom_instructions: str = ""
    preparation_strategy: PreparationStrategy = "fully_prepared"
    model_profile: str = ""
    prepared_slides_count: int = 0
    cache_hit: bool = False
    schema_version: str = "2.0"
    learning_objectives: list[str] = Field(default_factory=list)
    prerequisites: list[str] = Field(default_factory=list)
    chapters: list[ChapterPlan] = Field(default_factory=list)
    source_coverage_pages: list[int] = Field(default_factory=list)
    total_pages_or_slides: int = 0
    estimated_duration_minutes: int = 15
    estimated_duration_seconds: int = 0
    slides: list[TeachingSlide] = Field(default_factory=list)
    provider_used: str = "local_structured_planner"
    created_at: str = ""
    updated_at: str = ""
    warnings: list[str] = Field(default_factory=list)


class LessonGenerateRequest(BaseModel):
    session_id: str
    doc_id: str
    lecture_title: Optional[str] = Field(default=None, max_length=160)
    audience_level: Literal["school", "ug", "pg", "research"] = "ug"
    teaching_style: Literal["indian", "international"] = "indian"
    teaching_depth: Literal["summary", "standard", "deep"] = "standard"
    target_slide_count: Optional[int] = Field(default=None, ge=3, le=30)
    duration_minutes: int = Field(default=20, ge=5, le=120)
    theme: ThemeName = "garrf_institutional"
    preparation_strategy: PreparationStrategy = "fully_prepared"
    language: str = "English"
    math_depth: Literal["intuitive", "balanced", "rigorous"] = "balanced"
    custom_instructions: str = Field(default="", max_length=2000)
    config: Optional[ProviderConnectionConfig] = None
    allow_deterministic_fallback: bool = True
    bypass_cache: bool = False


class ExplainSlideVariantRequest(BaseModel):
    session_id: str
    lesson_id: str
    slide_id: str
    variant: Literal["simpler", "deeper"] = "simpler"
    config: Optional[ProviderConnectionConfig] = None
    allow_deterministic_fallback: bool = True


class ExplainSlideVariantResponse(BaseModel):
    lesson_id: str
    slide_id: str
    variant: Literal["simpler", "deeper"]
    explanation: str
    spoken_text: str
    cached: bool = False
    provider_used: str = "local_structured_planner"


class RegenerateSlideRequest(BaseModel):
    session_id: str
    lesson_id: str
    slide_id: str
    instruction: str = ""
    config: Optional[ProviderConnectionConfig] = None
    allow_deterministic_fallback: bool = True


class JobStatusResponse(BaseModel):
    job_id: str
    status: Literal["queued", "running", "completed", "failed", "cancelled"]
    progress: int = Field(ge=0, le=100)
    stage: str = ""
    message: str = ""
    completed_slides: int = 0
    total_slides: int = 0
    completed_segments: int = 0
    total_segments: int = 0
    elapsed_seconds: float = 0.0
    eta_seconds: Optional[float] = None
    can_resume: bool = False
    lesson_id: Optional[str] = None
    error: Optional[str] = None
