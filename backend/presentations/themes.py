"""Coordinated color palettes, typography, and layout geometry for Anna GARRF AI presentations."""

from dataclasses import dataclass
from pptx.dml.color import RGBColor


@dataclass(frozen=True)
class SlideThemeSpec:
    name: str
    display_name: str
    bg: RGBColor
    surface: RGBColor
    header_bg: RGBColor
    accent: RGBColor
    accent2: RGBColor
    title_fg: RGBColor
    body_fg: RGBColor
    muted_fg: RGBColor
    eq_bg: RGBColor
    border: RGBColor
    title_font: str = "Segoe UI"
    body_font: str = "Calibri"
    math_font: str = "Cambria Math"


THEMES: dict[str, SlideThemeSpec] = {
    "garrf_institutional": SlideThemeSpec(
        name="garrf_institutional",
        display_name="Anna GARRF Institutional",
        bg=RGBColor(246, 248, 250),
        surface=RGBColor(255, 255, 255),
        header_bg=RGBColor(16, 62, 47),     # GARRF deep academic emerald
        accent=RGBColor(16, 185, 129),
        accent2=RGBColor(217, 119, 6),       # Warm gold accent
        title_fg=RGBColor(15, 23, 42),
        body_fg=RGBColor(30, 41, 59),
        muted_fg=RGBColor(100, 116, 139),
        eq_bg=RGBColor(236, 253, 245),
        border=RGBColor(203, 213, 225),
    ),
    "modern_academic": SlideThemeSpec(
        name="modern_academic",
        display_name="Modern Academic",
        bg=RGBColor(248, 250, 252),
        surface=RGBColor(255, 255, 255),
        header_bg=RGBColor(15, 23, 42),
        accent=RGBColor(37, 99, 235),
        accent2=RGBColor(14, 165, 233),
        title_fg=RGBColor(15, 23, 42),
        body_fg=RGBColor(51, 65, 85),
        muted_fg=RGBColor(100, 116, 139),
        eq_bg=RGBColor(239, 246, 255),
        border=RGBColor(203, 213, 225),
    ),
    "engineering_technical": SlideThemeSpec(
        name="engineering_technical",
        display_name="Engineering & Technical",
        bg=RGBColor(241, 245, 249),
        surface=RGBColor(255, 255, 255),
        header_bg=RGBColor(30, 58, 95),
        accent=RGBColor(2, 132, 199),
        accent2=RGBColor(234, 88, 12),
        title_fg=RGBColor(15, 23, 42),
        body_fg=RGBColor(30, 41, 59),
        muted_fg=RGBColor(71, 85, 105),
        eq_bg=RGBColor(224, 242, 254),
        border=RGBColor(148, 163, 184),
    ),
    "dark_classroom": SlideThemeSpec(
        name="dark_classroom",
        display_name="Dark Chalkboard Classroom",
        bg=RGBColor(15, 23, 42),
        surface=RGBColor(26, 58, 46),
        header_bg=RGBColor(11, 18, 32),
        accent=RGBColor(52, 211, 153),
        accent2=RGBColor(251, 191, 36),
        title_fg=RGBColor(253, 230, 138),
        body_fg=RGBColor(241, 245, 249),
        muted_fg=RGBColor(148, 163, 184),
        eq_bg=RGBColor(6, 40, 31),
        border=RGBColor(51, 65, 85),
    ),
    "minimal_professional": SlideThemeSpec(
        name="minimal_professional",
        display_name="Minimal Professional",
        bg=RGBColor(255, 255, 255),
        surface=RGBColor(249, 250, 251),
        header_bg=RGBColor(31, 41, 55),
        accent=RGBColor(79, 70, 229),
        accent2=RGBColor(16, 185, 129),
        title_fg=RGBColor(17, 24, 39),
        body_fg=RGBColor(55, 65, 81),
        muted_fg=RGBColor(107, 114, 128),
        eq_bg=RGBColor(243, 244, 246),
        border=RGBColor(229, 231, 235),
    ),
}


def get_theme(name: str) -> SlideThemeSpec:
    return THEMES.get(name, THEMES["garrf_institutional"])
