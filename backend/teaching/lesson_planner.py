"""Staged AI lesson planner, PPTX slide script generator, semantic pointer resolver, and continuity guard."""

from datetime import datetime, timezone
import re
import uuid
from typing import Any, Optional

from ..providers.base import AIProvider, ProviderError
from ..providers.registry import create_provider
from ..schemas.ai import ChatMessage
from ..schemas.documents import DocumentIR, DocumentPageOrSlide
from ..schemas.lessons import (
    AvatarPose,
    ChapterPlan,
    ChartSpec,
    LayoutType,
    LessonGenerateRequest,
    LessonPlan,
    NarrationSegment,
    PointerTarget,
    RegenerateSlideRequest,
    TeachingAction,
    TeachingSlide,
    VisualElement,
)
from .lesson_store import JobRecord, lesson_store
from .prompts import (
    PLAN_JSON_SCHEMA,
    PROFESSOR_SYSTEM_PROMPT,
    SLIDE_JSON_SCHEMA,
    continuity_guidance,
    style_guidance,
)


VALID_LAYOUTS: set[str] = {
    "title_slide", "section_divider", "learning_objectives", "concept_intro",
    "definition_card", "two_column", "comparison_table", "process_flowchart",
    "architecture_diagram", "timeline", "mathematical_derivation", "worked_example",
    "image_explanation", "research_findings", "data_chart", "table",
    "case_study", "summary", "quiz", "references",
}

VALID_POSES: set[str] = {
    "welcome", "idle", "speak", "explain", "point",
    "emphasize", "listen", "think", "appreciate", "wait",
}

_STOP_MATCH = {
    "the", "and", "for", "that", "with", "this", "from", "are", "was", "were",
    "what", "when", "where", "which", "how", "why", "into", "about", "your",
    "let", "now", "look", "here", "next", "see", "can", "will", "not", "our",
    "slide", "point", "note", "very", "also", "more", "than", "then", "have",
}

# Only matches unquoted leading greetings/self-introductions
_LEADING_GREETING_PATTERNS = [
    re.compile(
        r"^\s*(?:welcome\s+back(?:\s+(?:everyone|students|class|all|again))?(?:\s+to\s+[^.!?:]+)?|"
        r"welcome\s+(?:everyone|students|class|all)(?:\s+to\s+[^.!?:]+)?|"
        r"welcome\s+to\s+(?:slide\s+\d+|this\s+slide|our\s+(?:next\s+)?slide|anna\s+garrf\s+ai)[^.!?:]*|"
        r"(?:hello|hi|hey)\s+(?:everyone|students|class|all|again)|"
        r"good\s+(?:morning|afternoon|evening)(?:\s+(?:everyone|students|class|all))?|"
        r"greetings(?:\s+(?:everyone|students|class))?)"
        r"[,!.:;\-\u2014\s]+",
        re.IGNORECASE,
    ),
    re.compile(
        r"^\s*(?:i\s+am|this\s+is)\s+(?:prof(?:essor)?\.?\s+)?(?:anna|garrf[- ]anna)(?:\s+ai)?[,!.:;\-\u2014\s]+",
        re.IGNORECASE,
    ),
]


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def strip_repetitive_greetings(text: str, is_opening_slide: bool) -> str:
    """Deterministically remove redundant greetings on mid-lecture slides without touching quoted text."""
    s = (text or "").strip()
    if is_opening_slide or not s:
        return s
    # Never alter a sentence that begins with a quotation mark
    if s[0] in ('"', "'", "\u201c", "\u2018"):
        return s

    cleaned = s
    for _ in range(3):
        changed = False
        for pat in _LEADING_GREETING_PATTERNS:
            m = pat.match(cleaned)
            if m and m.end() < len(cleaned) - 8:
                cleaned = cleaned[m.end():].lstrip()
                changed = True
                break
        if not changed:
            break

    if cleaned and cleaned[0].islower():
        cleaned = cleaned[0].upper() + cleaned[1:]
    return cleaned or s


def _keywords(text: str) -> set[str]:
    return {
        t
        for t in re.findall(r"[a-z0-9]+", (text or "").lower())
        if len(t) >= 3 and t not in _STOP_MATCH
    }


def _short_board_note(text: str, max_words: int = 12) -> str:
    clean = re.sub(r"\s+", " ", (text or "").strip()).strip(" •-\t")
    if not clean:
        return ""
    words = clean.split()
    if len(words) <= max_words:
        return clean
    return " ".join(words[:max_words]).rstrip(",;:-") + "…"


def _clean_bullets(lines: list[str], limit: int = 5) -> list[str]:
    out: list[str] = []
    for ln in lines:
        s = re.sub(r"\s+", " ", str(ln or "")).strip(" •-\t")
        if len(s) >= 4:
            out.append(s[:220])
        if len(out) >= limit:
            break
    return out


def _pick_layout(idx: int, total: int, page: DocumentPageOrSlide, prev_layout: str) -> LayoutType:
    if idx == 1:
        return "learning_objectives"
    if idx == total:
        return "summary"
    if page.tables and prev_layout != "comparison_table":
        return "comparison_table"
    if page.equations and prev_layout != "mathematical_derivation":
        return "mathematical_derivation"
    if page.images and prev_layout != "image_explanation":
        return "image_explanation"
    cycle: list[LayoutType] = [
        "concept_intro", "two_column", "process_flowchart",
        "definition_card", "worked_example", "research_findings",
    ]
    cand = cycle[(idx - 2) % len(cycle)]
    if cand == prev_layout:
        cand = cycle[(idx - 1) % len(cycle)]
    return cand


def _distribute_pages_across_slots(pages: list[DocumentPageOrSlide], slots: int) -> list[list[DocumentPageOrSlide]]:
    """Group ALL pages into `slots` logical buckets so no tail pages are silently dropped."""
    if not pages:
        return []
    slots = max(1, min(slots, len(pages)))
    groups: list[list[DocumentPageOrSlide]] = []
    n = len(pages)
    for i in range(slots):
        start = (i * n) // slots
        end = ((i + 1) * n) // slots
        if end <= start:
            end = start + 1
        groups.append(pages[start:end])
    return groups


def _build_visual_elements_for_slide(
    slide_id: str,
    title: str,
    bullets: list[str],
    equations: list[str],
    tables: list[list[list[str]]],
    diagram_nodes: list[str],
    example: str,
    page: Optional[DocumentPageOrSlide] = None,
) -> tuple[list[VisualElement], list[PointerTarget]]:
    elements: list[VisualElement] = []
    targets: list[PointerTarget] = []

    h_id = f"{slide_id}_heading"
    elements.append(VisualElement(element_id=h_id, kind="heading", content=title))
    targets.append(PointerTarget(target_element_id=h_id, label=title))

    for bi, b in enumerate(bullets, 1):
        bid = f"{slide_id}_b{bi}"
        elements.append(VisualElement(element_id=bid, kind="bullet", content=b))
        targets.append(PointerTarget(target_element_id=bid, label=f"Point {bi}"))

    for ei, eq in enumerate(equations, 1):
        eid = f"{slide_id}_eq{ei}"
        elements.append(VisualElement(element_id=eid, kind="equation", title=f"Equation {ei}", content=eq))
        targets.append(PointerTarget(target_element_id=eid, label=f"Equation {ei}"))

    for ti, tbl in enumerate(tables, 1):
        tid = f"{slide_id}_tbl{ti}"
        elements.append(VisualElement(element_id=tid, kind="table", title=f"Table {ti}", rows=tbl))
        targets.append(PointerTarget(target_element_id=tid, label=f"Table {ti}"))

    if diagram_nodes:
        did = f"{slide_id}_diag1"
        elements.append(
            VisualElement(
                element_id=did,
                kind="diagram",
                title="Concept Flow",
                content=" -> ".join(diagram_nodes[:6]),
            )
        )
        targets.append(PointerTarget(target_element_id=did, label="Diagram"))

    if page and page.images:
        for im in page.images[:2]:
            iid = f"{slide_id}_img{im.image_index}"
            elements.append(
                VisualElement(
                    element_id=iid,
                    kind="image",
                    title=f"Source Visual {im.image_index} (p./Slide {page.number})",
                    content=f"Refer to source visual #{im.image_index} on page/slide {page.number}.",
                    bbox=im.bbox,
                )
            )
            targets.append(
                PointerTarget(
                    target_element_id=iid,
                    label=f"Visual {im.image_index}",
                    bbox=im.bbox,
                )
            )

    if example:
        cid = f"{slide_id}_ex1"
        elements.append(VisualElement(element_id=cid, kind="callout", title="Practical Example", content=example))
        targets.append(PointerTarget(target_element_id=cid, label="Practical Example"))

    return elements, targets


def _resolve_semantic_target(
    seg: NarrationSegment,
    slide: TeachingSlide,
    seg_idx: int,
) -> tuple[Optional[str], str, str, str]:
    """Resolve a segment's true semantic target element ID, surface, target_kind, and board_reveal."""
    elements = slide.visual_elements
    by_id = {el.element_id: el for el in elements}
    by_kind: dict[str, list[VisualElement]] = {}
    for el in elements:
        by_kind.setdefault(el.kind, []).append(el)

    # 1. Explicit valid target_element_id
    explicit_surface = "surface" in getattr(seg, "model_fields_set", set())
    if seg.target_element_id and seg.target_element_id in by_id:
        el = by_id[seg.target_element_id]
        surface = (
            seg.surface
            if (explicit_surface and seg.surface in ("board", "slide", "none"))
            else ("slide" if el.kind == "image" else "board")
        )
        reveal = "equation" if el.kind == "equation" else ("visual" if el.kind in ("table", "diagram", "image", "chart") else ("example" if el.kind == "callout" else ("title" if el.kind == "heading" else "bullet")))
        return el.element_id, surface, el.kind, reveal

    # 2. Explicit "none" (conceptual narration with no pointer target)
    raw_kind = (seg.target_kind or "").strip().lower()
    if raw_kind == "none" or seg.surface == "none":
        return None, "none", "none", "note"

    # 3. Model-supplied semantic target_kind + 1-based target_index
    kind_map = {
        "heading": "heading",
        "title": "heading",
        "bullet": "bullet",
        "equation": "equation",
        "formula": "equation",
        "table": "table",
        "diagram": "diagram",
        "flowchart": "diagram",
        "image": "image",
        "figure": "image",
        "visual": "image",
        "example": "callout",
        "callout": "callout",
        "board_note": "bullet",
    }
    mapped_kind = kind_map.get(raw_kind)
    if mapped_kind and by_kind.get(mapped_kind):
        candidates = by_kind[mapped_kind]
        idx0 = max(0, min(len(candidates) - 1, (seg.target_index or 1) - 1))
        el = candidates[idx0]
        surface = (
            seg.surface
            if (explicit_surface and seg.surface in ("board", "slide", "none"))
            else ("slide" if el.kind == "image" else "board")
        )
        reveal = "equation" if el.kind == "equation" else ("visual" if el.kind in ("table", "diagram", "image", "chart") else ("example" if el.kind == "callout" else ("title" if el.kind == "heading" else "bullet")))
        return el.element_id, surface, mapped_kind, reveal

    # 4. Semantic content-based matching between spoken text and slide elements
    spoken_lower = (seg.spoken_text or "").lower()
    if re.search(r"\b(equation|formula|derive|symbol|equals|ratio|relation)\b", spoken_lower) and by_kind.get("equation"):
        el = by_kind["equation"][0]
        return el.element_id, "board", "equation", "equation"
    if re.search(r"\b(table|column|row|compare|comparison|values)\b", spoken_lower) and by_kind.get("table"):
        el = by_kind["table"][0]
        return el.element_id, "board", "table", "visual"
    if re.search(r"\b(figure|diagram|graph|chart|plot|curve|image|picture)\b", spoken_lower):
        if by_kind.get("image"):
            el = by_kind["image"][0]
            return el.element_id, "slide", "image", "visual"
        if by_kind.get("diagram"):
            el = by_kind["diagram"][0]
            return el.element_id, "board", "diagram", "visual"
    if re.search(r"\b(example|analogy|suppose|imagine|real[- ]world|practical|application)\b", spoken_lower) and by_kind.get("callout"):
        el = by_kind["callout"][0]
        return el.element_id, "board", "example", "example"

    seg_kw = _keywords(seg.spoken_text)
    if seg_kw:
        best_el: Optional[VisualElement] = None
        best_score = 0.0
        for el in elements:
            if el.kind == "heading" and seg_idx > 1:
                continue
            cand_text = " ".join([el.title, el.content] + [" ".join(r) for r in el.rows[:3]])
            el_kw = _keywords(cand_text)
            if not el_kw:
                continue
            overlap = len(seg_kw & el_kw)
            score = overlap / max(1.0, len(el_kw) ** 0.45)
            if overlap >= 1 and score > best_score:
                best_score = score
                best_el = el
        if best_el and best_score >= 0.45:
            surface = "slide" if best_el.kind == "image" else "board"
            reveal = "equation" if best_el.kind == "equation" else ("visual" if best_el.kind in ("table", "diagram", "image", "chart") else ("example" if best_el.kind == "callout" else ("title" if best_el.kind == "heading" else "bullet")))
            return best_el.element_id, surface, best_el.kind, reveal

    # 5. Opening segment references heading; otherwise keep neutral (no random pointer hopping!)
    if seg_idx == 1 and by_kind.get("heading"):
        return by_kind["heading"][0].element_id, "board", "heading", "title"
    return None, "none", "none", "note"


def _segments_to_actions(
    slide: TeachingSlide,
    is_opening_slide: bool = False,
) -> tuple[list[NarrationSegment], list[TeachingAction], str]:
    segs: list[NarrationSegment] = []
    actions: list[TeachingAction] = []

    for idx, seg in enumerate(slide.narration_segments, 1):
        spoken = strip_repetitive_greetings(seg.spoken_text.strip(), is_opening_slide=is_opening_slide)
        if not spoken:
            continue
        target, surface, tkind, reveal = _resolve_semantic_target(
            seg.model_copy(update={"spoken_text": spoken}), slide, idx
        )
        pose: AvatarPose = seg.pose if seg.pose in VALID_POSES else ("point" if target and surface in ("board", "slide") else "explain")
        note = (seg.blackboard_note or "").strip()
        if not note and idx > 1 and target is None:
            note = _short_board_note(spoken, 10)

        clean_seg = NarrationSegment(
            segment_id=seg.segment_id or f"{slide.slide_id}_seg{idx}",
            spoken_text=spoken,
            target_element_id=target,
            target_kind=tkind,
            target_index=seg.target_index,
            surface=surface,  # type: ignore[arg-type]
            blackboard_note=note,
            board_reveal=seg.board_reveal if seg.board_reveal != "note" else reveal,  # type: ignore[arg-type]
            pose=pose,
            pause_ms=seg.pause_ms,
        )
        segs.append(clean_seg)
        if target:
            actions.append(TeachingAction(action_type="point", target_element_id=target, pose=pose, pause_ms=100))
            actions.append(TeachingAction(action_type="highlight", target_element_id=target, pose=pose, pause_ms=0))
        actions.append(
            TeachingAction(
                action_type="speak",
                target_element_id=target,
                pose=pose,
                pause_ms=clean_seg.pause_ms,
                caption=clean_seg.spoken_text,
            )
        )

    if slide.transition_text:
        clean_trans = strip_repetitive_greetings(slide.transition_text, is_opening_slide=False)
        actions.append(
            TeachingAction(
                action_type="transition",
                pose="explain",
                pause_ms=260,
                caption=clean_trans,
            )
        )

    full_narration = " ".join(s.spoken_text for s in segs).strip()
    return segs, actions, full_narration


def _estimate_lesson_seconds(slides: list[TeachingSlide]) -> int:
    total_ms = 0
    for sl in slides:
        if sl.narration_segments:
            for seg in sl.narration_segments:
                words = max(1, len((seg.spoken_text or "").split()))
                total_ms += max(1400, int((words / 2.45) * 1000)) + (seg.pause_ms or 250)
        else:
            words = max(1, len((sl.teacher_narration or "").split()))
            total_ms += max(2500, int((words / 2.45) * 1000))
        total_ms += 700
    return max(10, round(total_ms / 1000))


async def _bounded_json_call(
    adapter: AIProvider,
    messages: list[ChatMessage],
    schema: dict[str, Any],
    retries: int = 2,
) -> dict[str, Any]:
    last_err: Exception | None = None
    for attempt in range(retries + 1):
        try:
            data, _ = await adapter.generate_structured_output(messages, schema)
            return data
        except ProviderError as exc:
            last_err = exc
            if exc.code != "malformed_json" or attempt >= retries:
                raise
            messages = [
                *messages,
                ChatMessage(role="user", content="Your previous output was not valid JSON. Return ONLY valid JSON matching the schema."),
            ]
    raise last_err  # type: ignore[misc]


def _filter_selected_pages(doc: DocumentIR, selected_pages: list[int]) -> list[DocumentPageOrSlide]:
    if not selected_pages:
        return list(doc.pages)
    wanted = {int(n) for n in selected_pages if int(n) >= 1}
    filtered = [p for p in doc.pages if p.number in wanted]
    return filtered or list(doc.pages)


def _build_document_outline(doc: DocumentIR, pages: Optional[list[DocumentPageOrSlide]] = None) -> str:
    use_pages = pages if pages is not None else doc.pages
    lines: list[str] = [f"Title: {doc.title} ({doc.file_type.upper()}, {doc.total_pages} total pages/slides)"]
    if len(use_pages) > 60:
        lines.append(f"(Showing overview of first 60 of {len(use_pages)} pages)")
    for p in use_pages[:60]:
        snippet = re.sub(r"\s+", " ", p.text)[:260]
        extras = []
        if p.equations:
            extras.append(f"{len(p.equations)} eq")
        if p.tables:
            extras.append(f"{len(p.tables)} tbl")
        if p.images:
            extras.append(f"{len(p.images)} img")
        if p.speaker_notes:
            extras.append("notes")
        tag = f" [{', '.join(extras)}]" if extras else ""
        lines.append(f"- Page/Slide {p.number}: {p.title}{tag} — {snippet}")
    return "\n".join(lines)


def _chart_from_tables(tables: list[list[list[str]]], title: str) -> Optional[ChartSpec]:
    if not tables:
        return None
    rows = tables[0]
    if len(rows) < 2 or len(rows[0]) < 2:
        return None
    cats: list[str] = []
    vals: list[float] = []
    for r in rows[1:8]:
        if len(r) < 2:
            continue
        num_m = re.search(r"-?\d+(?:\.\d+)?", r[1].replace(",", ""))
        if num_m:
            cats.append(r[0][:28] or f"Item {len(cats)+1}")
            vals.append(float(num_m.group(0)))
    if len(vals) >= 2:
        return ChartSpec(
            title=f"{title} — {rows[0][1][:30]}",
            chart_type="column",
            categories=cats,
            series_name=rows[0][1][:30] or "Value",
            values=vals,
        )
    return None


def _natural_transition_intro(slide_num: int, title: str, prev_title: str, teaching_style: str) -> str:
    if slide_num == 1:
        if teaching_style == "indian":
            return f"Welcome to today's lecture on {title}. Let us build clear physical intuition before diving into formal details."
        return f"Welcome to this lecture on {title}. We will move step by step from core intuition to practical application."
    if prev_title:
        return f"Building on {prev_title}, let us now examine {title}."
    return f"Next, let us look closely at {title} and understand why it matters."


def _deterministic_slide_from_page(
    slide_num: int,
    total_slides: int,
    title: str,
    layout: LayoutType,
    pages: list[DocumentPageOrSlide],
    req: LessonGenerateRequest,
    preserved_original: bool = False,
    prev_title: str = "",
) -> TeachingSlide:
    sid = f"sl_{slide_num:02d}"
    combined_lines: list[str] = []
    equations: list[str] = []
    tables: list[list[list[str]]] = []
    src_refs: list[int] = []
    notes = ""

    for p in pages:
        src_refs.append(p.number)
        for ln in p.text.splitlines():
            s = ln.strip()
            if s and s != p.title:
                combined_lines.append(s)
        equations.extend(e.text for e in p.equations[:3])
        for tbl in p.tables[:1]:
            tables.append(tbl.rows[:8])
        if p.speaker_notes and not notes:
            notes = p.speaker_notes

    bullets = _clean_bullets(combined_lines, limit=4) or [f"Core concept from page/slide {', '.join(map(str, src_refs))}."]
    diag_nodes = [b[:38] for b in bullets[:4]] if layout in ("process_flowchart", "architecture_diagram", "timeline") else []
    example = (
        notes
        if notes
        else (
            f"Think about how {title} applies when analyzing a real engineering structure or measurement signal."
            if (req.examples_focus and not preserved_original)
            else ""
        )
    )
    chart = _chart_from_tables(tables, title) if layout == "data_chart" or (tables and len(tables[0]) >= 3) else None

    first_page = pages[0] if pages else None
    elements, targets = _build_visual_elements_for_slide(
        sid, title, bullets, equations[:3], tables[:1], diag_nodes, example, first_page
    )

    intro = _natural_transition_intro(slide_num, title, prev_title, req.teaching_style)
    raw_segs = [
        NarrationSegment(
            segment_id=f"{sid}_seg1",
            spoken_text=intro,
            target_kind="heading",
            target_index=1,
            surface="board",
            blackboard_note=title[:64],
            board_reveal="title",
            pose="welcome" if slide_num == 1 else "explain",
        )
    ]
    for bi, b in enumerate(bullets, 1):
        raw_segs.append(
            NarrationSegment(
                segment_id=f"{sid}_seg{bi+1}",
                spoken_text=f"Key idea: {b}",
                target_kind="bullet",
                target_index=bi,
                surface="board",
                blackboard_note=_short_board_note(b, 10),
                board_reveal="bullet",
                pose="point" if bi % 2 == 1 else "explain",
            )
        )
    if equations:
        raw_segs.append(
            NarrationSegment(
                segment_id=f"{sid}_seq_eq",
                spoken_text=f"Observe the governing relation {equations[0]}, which links the key variables together.",
                target_kind="equation",
                target_index=1,
                surface="board",
                blackboard_note=equations[0][:60],
                board_reveal="equation",
                pose="point",
            )
        )
    if first_page and first_page.images and req.diagram_focus:
        raw_segs.append(
            NarrationSegment(
                segment_id=f"{sid}_seq_img",
                spoken_text=f"Refer to the visual diagram on source page {first_page.number} to see how these parts connect spatially.",
                target_kind="image",
                target_index=1,
                surface="slide",
                blackboard_note=f"See source visual (p./Slide {first_page.number})",
                board_reveal="visual",
                pose="point",
            )
        )
    if notes and preserved_original:
        raw_segs.append(
            NarrationSegment(
                segment_id=f"{sid}_seq_notes",
                spoken_text=f"From the presenter's notes: {notes}",
                target_kind="example" if example else "heading",
                target_index=1,
                surface="board",
                blackboard_note=_short_board_note(notes, 10),
                board_reveal="example",
                pose="emphasize",
            )
        )

    transition = (
        f"Next, let us build on {title} as we move to the following concept."
        if slide_num < total_slides
        else "Let us conclude here by reviewing the main ideas we covered."
    )
    slide = TeachingSlide(
        slide_id=sid,
        slide_number=slide_num,
        title=title,
        learning_objective=f"Understand and explain {title}",
        source_refs=src_refs,
        layout_type=layout,
        visible_bullets=bullets,
        visual_elements=elements,
        equations=equations[:3],
        tables=tables[:1],
        chart_spec=chart,
        diagram_nodes=diag_nodes,
        speaker_notes=notes,
        narration_segments=raw_segs,
        pointer_targets=targets,
        practical_example=example,
        understanding_question=f"In your own words, why is {title} significant here?",
        transition_text=transition,
        preserved_original=preserved_original,
    )
    segs, actions, full_narr = _segments_to_actions(slide, is_opening_slide=(slide_num == 1))
    slide.narration_segments = segs
    slide.teaching_actions = actions
    slide.teacher_narration = full_narr
    if not slide.speaker_notes:
        slide.speaker_notes = full_narr
    return slide


def _parse_ai_segments(raw_list: list[Any], slide_id: str, is_opening: bool) -> list[NarrationSegment]:
    out: list[NarrationSegment] = []
    for si, item in enumerate(raw_list, 1):
        if not isinstance(item, dict):
            continue
        spoken = strip_repetitive_greetings(str(item.get("spoken_text", "")).strip(), is_opening_slide=is_opening)
        if not spoken:
            continue
        pose = item.get("pose") if item.get("pose") in VALID_POSES else "explain"
        raw_surface = str(item.get("surface") or "").strip().lower()
        raw_idx = item.get("target_index")
        t_idx = int(raw_idx) if isinstance(raw_idx, (int, float)) and raw_idx >= 1 else None
        seg_kwargs: dict[str, Any] = {
            "segment_id": f"{slide_id}_seg{si}",
            "spoken_text": spoken,
            "target_kind": str(item.get("target_kind") or "").strip().lower() or None,
            "target_index": t_idx,
            "blackboard_note": str(item.get("blackboard_note") or "").strip()[:140],
            "pose": pose,
        }
        if raw_surface in ("board", "slide", "none"):
            seg_kwargs["surface"] = raw_surface
        out.append(NarrationSegment(**seg_kwargs))
    return out


async def build_lesson_outline(
    doc: DocumentIR,
    req: LessonGenerateRequest,
    provider_override: Optional[AIProvider] = None,
) -> dict[str, Any]:
    """Generate a reviewable lesson outline before committing to full lecture preparation."""
    pages = _filter_selected_pages(doc, req.selected_pages)
    if doc.file_type == "pptx" and not req.redesign_pptx:
        return {
            "lesson_title": req.lecture_title or doc.title,
            "workflow": "pptx_teaching",
            "preserved_original": True,
            "generation_mode": "preserved_pptx",
            "learning_objectives": [f"Understand concepts presented in {doc.title}"],
            "slide_plan": [
                {
                    "slide_number": p.number,
                    "title": p.title or f"Slide {p.number}",
                    "layout_type": "image_explanation" if p.images else "concept_intro",
                    "source_pages": [p.number],
                    "learning_objective": f"Explain {p.title or f'Slide {p.number}'}",
                }
                for p in pages
            ],
        }

    adapter: Optional[AIProvider] = provider_override
    if adapter is None and req.config is not None:
        adapter = create_provider(req.config)

    desired_slides = req.target_slide_count or min(12, max(4, len(pages) + 2))
    outline = _build_document_outline(doc, pages)
    if adapter:
        try:
            plan_json = await _bounded_json_call(
                adapter,
                [
                    ChatMessage(role="system", content=PROFESSOR_SYSTEM_PROMPT),
                    ChatMessage(
                        role="user",
                        content=(
                            f"Create a conceptual university presentation outline for this document.\n"
                            f"{style_guidance(req)}\n"
                            f"Target approximately {desired_slides} teaching slides (do NOT mirror pages 1-to-1; synthesize logically).\n"
                            f"Document Outline:\n{outline}"
                        ),
                    ),
                ],
                PLAN_JSON_SCHEMA,
            )
            if isinstance(plan_json.get("slide_plan"), list) and plan_json["slide_plan"]:
                return {
                    "lesson_title": req.lecture_title or str(plan_json.get("lesson_title") or doc.title),
                    "workflow": "pdf_to_ppt",
                    "preserved_original": False,
                    "generation_mode": "ai_generated",
                    "prerequisites": plan_json.get("prerequisites", [])[:6],
                    "learning_objectives": plan_json.get("learning_objectives", [])[:6],
                    "slide_plan": plan_json["slide_plan"][:20],
                }
        except Exception:
            pass

    content_slots = max(2, desired_slides - 2)
    groups = _distribute_pages_across_slots(pages, content_slots)
    slide_plan = [
        {
            "title": f"{req.lecture_title or doc.title} — Learning Objectives",
            "layout_type": "learning_objectives",
            "source_pages": [pages[0].number] if pages else [1],
            "learning_objective": f"Outline key goals for {doc.title}",
        }
    ]
    prev_lay = "learning_objectives"
    for idx, grp in enumerate(groups, 2):
        lay = _pick_layout(idx, len(groups) + 2, grp[0], prev_lay)
        prev_lay = lay
        label = grp[0].title if len(grp) == 1 else f"{grp[0].title} (pp. {grp[0].number}–{grp[-1].number})"
        slide_plan.append({
            "title": label or f"Topic {idx - 1}",
            "layout_type": lay,
            "source_pages": [p.number for p in grp],
            "learning_objective": f"Understand {grp[0].title}",
        })
    slide_plan.append({
        "title": "Summary & Key Takeaways",
        "layout_type": "summary",
        "source_pages": [p.number for p in pages[:3]],
        "learning_objective": "Synthesize core ideas",
    })
    return {
        "lesson_title": req.lecture_title or doc.title,
        "workflow": "pdf_to_ppt",
        "preserved_original": False,
        "generation_mode": "structured_fallback",
        "learning_objectives": [f"Explain core concepts of {doc.title}"],
        "slide_plan": slide_plan,
    }


async def generate_lesson_plan(
    doc: DocumentIR,
    req: LessonGenerateRequest,
    job: Optional[JobRecord] = None,
    provider_override: Optional[AIProvider] = None,
) -> LessonPlan:
    """Execute staged lesson planning for Workflow A (PDF/DOCX -> PPT) and Workflow B (PPTX teaching)."""
    lesson_id = f"les_{uuid.uuid4().hex[:10]}"
    preserve_pptx = doc.file_type == "pptx" and not req.redesign_pptx
    workflow = "pptx_teaching" if preserve_pptx else "pdf_to_ppt"
    warnings: list[str] = list(doc.extraction_warnings)
    selected_pages = _filter_selected_pages(doc, req.selected_pages)
    page_map = {p.number: p for p in doc.pages}
    lesson_title_override = (req.lecture_title or "").strip()

    adapter: Optional[AIProvider] = provider_override
    if adapter is None and req.config is not None:
        adapter = create_provider(req.config)
    elif adapter is None and not req.allow_deterministic_fallback:
        raise ProviderError("No AI provider configured for lesson generation.", status_code=400)

    provider_label = (
        f"{adapter.config.provider}:{adapter.config.model or 'default'}"
        if adapter
        else "deterministic_structured_planner"
    )
    ai_slide_success_count = 0
    now = _now_iso()

    # Workflow B: Uploaded PPTX — strictly preserve original slide order & content unless redesign_pptx=True
    if workflow == "pptx_teaching":
        if job:
            job.stage = "analyzing_presentation"
            job.progress = 12
            job.message = f"Analyzing uploaded PPTX ({len(selected_pages)} slides)…"

        outline = _build_document_outline(doc, selected_pages)
        slides: list[TeachingSlide] = []
        total = max(1, len(selected_pages))
        prev_title = ""

        for idx, p in enumerate(selected_pages, 1):
            next_title = selected_pages[idx].title if idx < len(selected_pages) else ""
            position = "opening" if idx == 1 else ("closing" if idx == total else "body")
            if job:
                job.stage = "generating_slide_scripts"
                job.progress = 12 + int(80 * idx / total)
                job.message = f"Preparing professor explanation for Slide {idx}/{total}…"

            base_slide = _deterministic_slide_from_page(
                idx, total, p.title or f"Slide {idx}",
                "image_explanation" if p.images else "concept_intro",
                [p], req, preserved_original=True, prev_title=prev_title,
            )
            if adapter:
                try:
                    cont = continuity_guidance(position, idx, total, prev_title=prev_title, next_title=next_title)
                    raw_slide = await _bounded_json_call(
                        adapter,
                        [
                            ChatMessage(role="system", content=PROFESSOR_SYSTEM_PROMPT),
                            ChatMessage(
                                role="user",
                                content=(
                                    f"Whole Presentation Outline:\n{outline}\n\n"
                                    f"{cont}\n\n"
                                    f"Prepare a natural professor teaching script for ORIGINAL Slide {idx} of {total}.\n"
                                    f"Preserve the original slide content on the left; write concise progressive chalk notes for the right blackboard.\n"
                                    f"Slide Title: {p.title}\n"
                                    f"Slide Text:\n{p.text}\n"
                                    f"Speaker Notes:\n{p.speaker_notes}\n"
                                    f"{style_guidance(req)}"
                                ),
                            ),
                        ],
                        SLIDE_JSON_SCHEMA,
                    )
                    nar_list = _parse_ai_segments(raw_slide.get("narration_segments", []), base_slide.slide_id, is_opening=(idx == 1))
                    if nar_list:
                        ai_slide_success_count += 1
                        base_slide.narration_segments = nar_list
                        base_slide.understanding_question = str(raw_slide.get("understanding_question") or base_slide.understanding_question)
                        base_slide.transition_text = strip_repetitive_greetings(
                            str(raw_slide.get("transition_text") or base_slide.transition_text),
                            is_opening_slide=False,
                        )
                        segs, actions, full_narr = _segments_to_actions(base_slide, is_opening_slide=(idx == 1))
                        base_slide.narration_segments = segs
                        base_slide.teaching_actions = actions
                        base_slide.teacher_narration = full_narr
                        if not base_slide.speaker_notes:
                            base_slide.speaker_notes = full_narr
                except Exception as exc:
                    warnings.append(f"Slide {idx} used fallback script: {exc}")

            prev_title = base_slide.title
            slides.append(base_slide)

        est_sec = _estimate_lesson_seconds(slides)
        plan = LessonPlan(
            lesson_id=lesson_id,
            session_id=req.session_id,
            source_doc_id=doc.doc_id,
            source_filename=doc.filename,
            source_file_type=doc.file_type,
            source_checksum=doc.content_checksum,
            workflow="pptx_teaching",
            generation_mode="preserved_pptx",
            lesson_title=lesson_title_override or doc.title,
            audience_level=req.audience_level,
            teaching_style=req.teaching_style,
            theme=req.theme,
            custom_instructions=(req.custom_instructions or "").strip(),
            learning_objectives=[f"Master concepts in {lesson_title_override or doc.title}"],
            chapters=[ChapterPlan(chapter_id="ch_1", title=lesson_title_override or doc.title, slide_numbers=[s.slide_number for s in slides])],
            source_coverage_pages=[p.number for p in selected_pages],
            total_pages_or_slides=len(doc.pages),
            estimated_duration_minutes=max(1, round(est_sec / 60)),
            estimated_duration_seconds=est_sec,
            slides=slides,
            provider_used=provider_label if ai_slide_success_count > 0 else "deterministic_structured_planner",
            created_at=now,
            updated_at=now,
            warnings=warnings,
        )
        lesson_store.save(plan)
        return plan

    # Workflow A: PDF / DOCX / TXT -> Conceptual Outline -> Designed Teaching Slides
    if job:
        job.stage = "understanding_document"
        job.progress = 12
        job.message = f"Extracting concepts and learning objectives from {len(selected_pages)} page(s)…"

    outline = _build_document_outline(doc, selected_pages)
    desired_slides = req.target_slide_count or min(12, max(4, len(selected_pages) + 2))
    plan_json: Optional[dict[str, Any]] = None

    if adapter:
        try:
            plan_json = await _bounded_json_call(
                adapter,
                [
                    ChatMessage(role="system", content=PROFESSOR_SYSTEM_PROMPT),
                    ChatMessage(
                        role="user",
                        content=(
                            f"Create a structured, genuinely conceptual university presentation plan for this document.\n"
                            f"{style_guidance(req)}\n"
                            f"Target approximately {desired_slides} teaching slides (including learning objectives and summary/quiz). "
                            f"DO NOT simply turn each PDF page into a slide copy — organize concepts logically for teaching.\n"
                            f"Vary layout_type across slides using: learning_objectives, concept_intro, definition_card, two_column, comparison_table, process_flowchart, mathematical_derivation, worked_example, image_explanation, data_chart, summary, quiz.\n\n"
                            f"Document Outline:\n{outline}"
                        ),
                    ),
                ],
                PLAN_JSON_SCHEMA,
            )
        except Exception as exc:
            warnings.append(f"Lesson plan AI fallback used: {exc}")

    # Normalize AI outline or build full-coverage grouped fallback outline (never silently drops tail pages)
    slides_spec: list[dict[str, Any]] = []
    if plan_json and isinstance(plan_json.get("slide_plan"), list) and plan_json["slide_plan"]:
        lesson_title = lesson_title_override or str(plan_json.get("lesson_title") or doc.title)
        prerequisites = [str(x) for x in plan_json.get("prerequisites", [])][:6]
        objectives = [str(x) for x in plan_json.get("learning_objectives", [])][:6] or [f"Understand key principles of {doc.title}"]
        for idx, item in enumerate(plan_json["slide_plan"][:20], 1):
            raw_lay = str(item.get("layout_type") or "concept_intro")
            lay: LayoutType = raw_lay if raw_lay in VALID_LAYOUTS else "concept_intro"  # type: ignore[assignment]
            srcs = [int(n) for n in item.get("source_pages", []) if int(n) in page_map] or [
                selected_pages[min(idx - 1, len(selected_pages) - 1)].number
            ]
            slides_spec.append(
                {
                    "title": str(item.get("title") or f"Topic {idx}"),
                    "layout": lay,
                    "pages": srcs,
                    "objective": str(item.get("learning_objective") or ""),
                }
            )
    else:
        lesson_title = lesson_title_override or doc.title
        prerequisites = ["Foundational engineering mathematics and science"]
        objectives = [
            f"Explain core concepts of {doc.title}",
            "Interpret key equations, tables, and real-world applications",
        ]
        if not adapter:
            warnings.append(
                "No verified AI provider was connected; generated a structured draft outline without LLM synthesis."
            )

        slides_spec.append({
            "title": f"{lesson_title} — Learning Objectives",
            "layout": "learning_objectives",
            "pages": [selected_pages[0].number] if selected_pages else [1],
            "objective": objectives[0],
        })
        content_slots = max(1, desired_slides - 2)
        grouped = _distribute_pages_across_slots(selected_pages, content_slots)
        prev_lay = "learning_objectives"
        for i, grp in enumerate(grouped, 2):
            lay = _pick_layout(i, len(grouped) + 2, grp[0], prev_lay)
            prev_lay = lay
            if len(grp) == 1:
                stitle = grp[0].title or f"Section {grp[0].number}"
            else:
                stitle = f"{grp[0].title or f'Section {grp[0].number}'} (pp. {grp[0].number}–{grp[-1].number})"
            slides_spec.append({
                "title": stitle,
                "layout": lay,
                "pages": [p.number for p in grp],
                "objective": f"Understand {grp[0].title or 'core concept'}",
            })
        slides_spec.append({
            "title": "Summary & Key Takeaways",
            "layout": "summary",
            "pages": [p.number for p in selected_pages[-2:]] if len(selected_pages) >= 2 else [selected_pages[0].number],
            "objective": "Synthesize lesson concepts",
        })

    # Stage 2: Generate slide content, progressive blackboard notes & professor narration
    slides: list[TeachingSlide] = []
    total_with_title = len(slides_spec) + 1
    covered_pages: set[int] = set()

    # Opening title slide — the ONE place where Prof. Anna welcomes the class
    welcome_line = (
        f"Welcome to Anna GARRF AI. Today we will explore {lesson_title} step by step, building intuition before formal equations."
        if req.teaching_style == "indian"
        else f"Welcome to this lecture on {lesson_title}. We will work from core intuition to rigorous application."
    )
    title_slide = TeachingSlide(
        slide_id="sl_00_title",
        slide_number=1,
        title=lesson_title,
        learning_objective=objectives[0] if objectives else "",
        source_refs=[selected_pages[0].number] if selected_pages else [1],
        layout_type="title_slide",
        visible_bullets=objectives[:3],
        visual_elements=[
            VisualElement(element_id="sl_00_heading", kind="heading", content=lesson_title),
            *[VisualElement(element_id=f"sl_00_b{i}", kind="bullet", content=o) for i, o in enumerate(objectives[:3], 1)],
        ],
        narration_segments=[
            NarrationSegment(
                segment_id="sl_00_seg1",
                spoken_text=welcome_line,
                target_kind="heading",
                target_index=1,
                surface="board",
                blackboard_note=lesson_title[:64],
                board_reveal="title",
                pose="welcome",
            )
        ],
        transition_text="Let us look at our roadmap first.",
    )
    s0, a0, n0 = _segments_to_actions(title_slide, is_opening_slide=True)
    title_slide.narration_segments, title_slide.teaching_actions, title_slide.teacher_narration = s0, a0, n0
    title_slide.speaker_notes = n0
    slides.append(title_slide)

    prev_title = title_slide.title
    for idx, spec in enumerate(slides_spec, 2):
        next_title = slides_spec[idx - 1]["title"] if (idx - 1) < len(slides_spec) else ""
        position = "closing" if idx == total_with_title else "body"
        if job:
            job.stage = "generating_slides"
            job.progress = 18 + int(76 * idx / total_with_title)
            job.message = f"Designing slide {idx}/{total_with_title}: {spec['title'][:48]}…"

        src_pages = [page_map[n] for n in spec["pages"] if n in page_map] or [selected_pages[0]]
        covered_pages.update(p.number for p in src_pages)
        slide = _deterministic_slide_from_page(
            idx, total_with_title, spec["title"], spec["layout"], src_pages, req,
            preserved_original=False, prev_title=prev_title,
        )
        if spec.get("objective"):
            slide.learning_objective = spec["objective"]

        if adapter:
            src_context = "\n\n".join(f"[Page {p.number} — {p.title}]\n{p.text[:1600]}" for p in src_pages)
            cont = continuity_guidance(position, idx, total_with_title, prev_title=prev_title, next_title=next_title)
            try:
                raw_s = await _bounded_json_call(
                    adapter,
                    [
                        ChatMessage(role="system", content=PROFESSOR_SYSTEM_PROMPT),
                        ChatMessage(
                            role="user",
                            content=(
                                f"Lesson Title: {lesson_title}\n"
                                f"Slide #{idx} Title: {spec['title']} | Layout: {spec['layout']}\n"
                                f"{cont}\n"
                                f"{style_guidance(req)}\n\n"
                                f"Source Evidence:\n{src_context}\n\n"
                                "Produce:\n"
                                "- 3-5 concise educational visible_bullets (NOT copied paragraphs)\n"
                                "- any equations, optional diagram_nodes, grounded practical_example, understanding_question, transition_text\n"
                                "- natural professor narration_segments with target_kind, target_index, surface ('board'/'slide'/'none'), and concise blackboard_note for progressive chalk reveal."
                            ),
                        ),
                    ],
                    SLIDE_JSON_SCHEMA,
                )
                ai_slide_success_count += 1
                slide.title = str(raw_s.get("title") or slide.title)
                if raw_s.get("visible_bullets"):
                    slide.visible_bullets = _clean_bullets(raw_s["visible_bullets"], limit=5)
                if raw_s.get("equations"):
                    slide.equations = [str(e) for e in raw_s["equations"][:4]]
                if raw_s.get("diagram_nodes"):
                    slide.diagram_nodes = [str(d) for d in raw_s["diagram_nodes"][:6]]
                if raw_s.get("practical_example"):
                    slide.practical_example = str(raw_s["practical_example"])
                if raw_s.get("understanding_question"):
                    slide.understanding_question = str(raw_s["understanding_question"])
                if raw_s.get("transition_text"):
                    slide.transition_text = strip_repetitive_greetings(str(raw_s["transition_text"]), is_opening_slide=False)

                els, targs = _build_visual_elements_for_slide(
                    slide.slide_id, slide.title, slide.visible_bullets, slide.equations,
                    slide.tables, slide.diagram_nodes, slide.practical_example, src_pages[0],
                )
                slide.visual_elements = els
                slide.pointer_targets = targs

                ai_segs = _parse_ai_segments(raw_s.get("narration_segments", []), slide.slide_id, is_opening=False)
                if ai_segs:
                    slide.narration_segments = ai_segs
                    segs, actions, full_narr = _segments_to_actions(slide, is_opening_slide=False)
                    slide.narration_segments = segs
                    slide.teaching_actions = actions
                    slide.teacher_narration = full_narr
                    slide.speaker_notes = full_narr
            except Exception as exc:
                warnings.append(f"Slide {idx} used deterministic fallback: {exc}")

        prev_title = slide.title
        slides.append(slide)

    missing_pages = [p.number for p in selected_pages if p.number not in covered_pages]
    if missing_pages:
        warnings.append(f"Source pages not directly mapped to dedicated slides: {missing_pages[:10]}")

    est_sec = _estimate_lesson_seconds(slides)
    gen_mode = "ai_generated" if (adapter and ai_slide_success_count > 0) else "structured_fallback"
    plan = LessonPlan(
        lesson_id=lesson_id,
        session_id=req.session_id,
        source_doc_id=doc.doc_id,
        source_filename=doc.filename,
        source_file_type=doc.file_type,
        source_checksum=doc.content_checksum,
        workflow="pdf_to_ppt",
        generation_mode=gen_mode,  # type: ignore[arg-type]
        lesson_title=lesson_title,
        audience_level=req.audience_level,
        teaching_style=req.teaching_style,
        theme=req.theme,
        custom_instructions=(req.custom_instructions or "").strip(),
        learning_objectives=objectives,
        prerequisites=prerequisites,
        chapters=[
            ChapterPlan(
                chapter_id="ch_1",
                title=lesson_title,
                prerequisites=prerequisites,
                learning_objectives=objectives,
                slide_numbers=[s.slide_number for s in slides],
            )
        ],
        source_coverage_pages=sorted(covered_pages),
        total_pages_or_slides=doc.total_pages,
        estimated_duration_minutes=max(1, round(est_sec / 60)),
        estimated_duration_seconds=est_sec,
        slides=slides,
        provider_used=provider_label if gen_mode == "ai_generated" else "deterministic_structured_planner",
        created_at=now,
        updated_at=now,
        warnings=warnings,
    )
    lesson_store.save(plan)
    return plan


async def regenerate_single_slide(
    doc: DocumentIR,
    lesson: LessonPlan,
    req: RegenerateSlideRequest,
    provider_override: Optional[AIProvider] = None,
) -> TeachingSlide:
    """Regenerate a single slide inside an existing LessonPlan without rebuilding the entire deck."""
    target_idx = next((i for i, s in enumerate(lesson.slides) if s.slide_id == req.slide_id), None)
    if target_idx is None:
        raise KeyError(f"Slide '{req.slide_id}' not found in lesson '{lesson.lesson_id}'.")

    old_slide = lesson.slides[target_idx]
    prev_title = lesson.slides[target_idx - 1].title if target_idx > 0 else ""
    next_title = lesson.slides[target_idx + 1].title if target_idx + 1 < len(lesson.slides) else ""
    is_opening = target_idx == 0

    page_map = {p.number: p for p in doc.pages}
    src_pages = [page_map[n] for n in old_slide.source_refs if n in page_map] or [doc.pages[0]]

    adapter: Optional[AIProvider] = provider_override
    if adapter is None and req.config is not None:
        adapter = create_provider(req.config)

    gen_req = LessonGenerateRequest(
        session_id=lesson.session_id,
        doc_id=lesson.source_doc_id,
        audience_level=lesson.audience_level,
        teaching_style=lesson.teaching_style,
        theme=lesson.theme,
        custom_instructions=lesson.custom_instructions,
    )
    new_slide = _deterministic_slide_from_page(
        old_slide.slide_number, len(lesson.slides), old_slide.title, old_slide.layout_type,
        src_pages, gen_req, preserved_original=old_slide.preserved_original, prev_title=prev_title,
    )
    if adapter:
        src_ctx = "\n\n".join(f"[Page {p.number}]\n{p.text[:1400]}" for p in src_pages)
        cont = continuity_guidance(
            "opening" if is_opening else ("closing" if target_idx == len(lesson.slides) - 1 else "body"),
            old_slide.slide_number,
            len(lesson.slides),
            prev_title=prev_title,
            next_title=next_title,
        )
        raw_s = await _bounded_json_call(
            adapter,
            [
                ChatMessage(role="system", content=PROFESSOR_SYSTEM_PROMPT),
                ChatMessage(
                    role="user",
                    content=(
                        f"Regenerate Slide #{old_slide.slide_number} ('{old_slide.title}').\n"
                        f"{cont}\n"
                        f"Additional Lecturer Instruction: {req.instruction or 'Improve clarity, intuition, and visual structure.'}\n"
                        f"Source Evidence:\n{src_ctx}"
                    ),
                ),
            ],
            SLIDE_JSON_SCHEMA,
        )
        new_slide.title = str(raw_s.get("title") or new_slide.title)
        if raw_s.get("visible_bullets"):
            new_slide.visible_bullets = _clean_bullets(raw_s["visible_bullets"], limit=5)
        if raw_s.get("practical_example"):
            new_slide.practical_example = str(raw_s["practical_example"])
        els, targs = _build_visual_elements_for_slide(
            new_slide.slide_id, new_slide.title, new_slide.visible_bullets, new_slide.equations,
            new_slide.tables, new_slide.diagram_nodes, new_slide.practical_example, src_pages[0],
        )
        new_slide.visual_elements, new_slide.pointer_targets = els, targs
        ai_segs = _parse_ai_segments(raw_s.get("narration_segments", []), new_slide.slide_id, is_opening=is_opening)
        if ai_segs:
            new_slide.narration_segments = ai_segs
            segs, actions, full_narr = _segments_to_actions(new_slide, is_opening_slide=is_opening)
            new_slide.narration_segments, new_slide.teaching_actions, new_slide.teacher_narration = segs, actions, full_narr
            new_slide.speaker_notes = full_narr

    lesson.slides[target_idx] = new_slide
    lesson.estimated_duration_seconds = _estimate_lesson_seconds(lesson.slides)
    lesson.updated_at = _now_iso()
    lesson_store.save(lesson)
    return new_slide
