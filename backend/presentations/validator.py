"""Layout density, text overflow, and visual geometry validator for TeachingSlide decks."""

from pydantic import BaseModel, Field
from ..schemas.lessons import LessonPlan, TeachingSlide


class LayoutValidationReport(BaseModel):
    ok: bool = True
    warnings: list[str] = Field(default_factory=list)
    fixes_applied: list[str] = Field(default_factory=list)


def validate_and_normalize_slide(slide: TeachingSlide) -> list[str]:
    """Ensure slide content fits slide cards cleanly without overflow or unreadable density."""
    fixes: list[str] = []
    if len(slide.title) > 110:
        slide.title = slide.title[:107].rstrip() + "..."
        fixes.append(f"Slide {slide.slide_number}: trimmed long title to prevent wrapping overflow.")

    if len(slide.visible_bullets) > 6:
        slide.visible_bullets = slide.visible_bullets[:6]
        fixes.append(f"Slide {slide.slide_number}: capped visible bullets at 6 for readability.")

    cleaned_bullets: list[str] = []
    for b in slide.visible_bullets:
        if len(b) > 210:
            cleaned_bullets.append(b[:207].rstrip() + "...")
            fixes.append(f"Slide {slide.slide_number}: shortened dense bullet to <= 210 chars.")
        else:
            cleaned_bullets.append(b)
    slide.visible_bullets = cleaned_bullets

    if slide.tables:
        tbl = slide.tables[0]
        if len(tbl) > 7 or (tbl and len(tbl[0]) > 6):
            slide.tables[0] = [row[:6] for row in tbl[:7]]
            fixes.append(f"Slide {slide.slide_number}: trimmed oversized table to 7x6 for slide fit.")

    if len(slide.equations) > 4:
        slide.equations = slide.equations[:4]
        fixes.append(f"Slide {slide.slide_number}: capped equations per slide at 4.")

    return fixes


def validate_deck_layout(lesson: LessonPlan) -> LayoutValidationReport:
    all_fixes: list[str] = []
    warnings: list[str] = []
    seen_layouts: list[str] = []

    for sl in lesson.slides:
        all_fixes.extend(validate_and_normalize_slide(sl))
        seen_layouts.append(sl.layout_type)
        if not sl.visible_bullets and not sl.tables and not sl.equations and not sl.diagram_nodes:
            warnings.append(f"Slide {sl.slide_number} ('{sl.title}') has sparse visual content.")

    if len(lesson.slides) >= 4 and len(set(seen_layouts)) == 1:
        warnings.append("All slides share the same layout_type; consider varying layouts.")

    return LayoutValidationReport(ok=True, warnings=warnings, fixes_applied=all_fixes)
