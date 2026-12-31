"""Staged AI lesson planner, PPTX slide script generator, and slide validator."""

import re
import uuid
from typing import Any, Optional

from ..local_ai.model_config import get_model_profile
from ..providers.base import AIProvider, ProviderError
from ..providers.registry import create_provider
from ..schemas.ai import ChatMessage
from ..schemas.documents import DocumentIR, DocumentPageOrSlide
from ..schemas.lessons import (
    AvatarPose,
    ChapterPlan,
    ChartSpec,
    ExplainSlideVariantRequest,
    ExplainSlideVariantResponse,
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
from .playback import prepare_lesson_narration, prepare_slide_narration, verbalize_math_text
from .prompts import PLAN_JSON_SCHEMA, PROFESSOR_SYSTEM_PROMPT, SLIDE_JSON_SCHEMA, style_guidance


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


def _build_visual_elements_for_slide(
    slide_id: str,
    title: str,
    bullets: list[str],
    equations: list[str],
    tables: list[list[list[str]]],
    diagram_nodes: list[str],
    example: str,
    page: Optional[DocumentPageOrSlide] = None,
    pages: Optional[list[DocumentPageOrSlide]] = None,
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

    page_list = pages or ([page] if page else [])
    seen_imgs: set[tuple[int, int]] = set()
    img_added = 0
    for pg in page_list:
        for im in pg.images:
            key = (pg.number, im.image_index)
            if key in seen_imgs:
                continue
            seen_imgs.add(key)
            iid = f"{slide_id}_img{im.image_index}"
            cap = im.caption or f"Source Visual {im.image_index} (p./Slide {pg.number})"
            elements.append(
                VisualElement(
                    element_id=iid,
                    kind="image",
                    title=cap,
                    caption=cap,
                    content=im.asset_id or "",
                    asset_url=im.asset_url or "",
                    page_or_slide=pg.number,
                    bbox=im.bbox,
                )
            )
            targets.append(
                PointerTarget(
                    target_element_id=iid,
                    label=cap[:60],
                    bbox=im.bbox,
                )
            )
            img_added += 1
            if img_added >= 2:
                break
        if img_added >= 2:
            break

    if example:
        cid = f"{slide_id}_ex1"
        elements.append(VisualElement(element_id=cid, kind="callout", title="Practical Example", content=example))
        targets.append(PointerTarget(target_element_id=cid, label="Practical Example"))

    return elements, targets


def _semantic_tokens(text: str) -> set[str]:
    stop = {
        "the", "and", "for", "with", "that", "this", "from", "into", "about", "what",
        "when", "where", "which", "your", "here", "look", "notice", "let", "now", "see",
    }
    return {
        t for t in re.findall(r"[a-z0-9]{3,}", str(text or "").lower())
        if t not in stop
    }


def _match_semantic_target(
    spoken_text: str,
    elements: list[VisualElement],
    targets: list[PointerTarget],
) -> tuple[Optional[str], Any]:
    """Select an accurate visual target ONLY when the explanation meaningfully refers to it.

    Returns (target_element_id, bbox). Purely conceptual segments return (None, None)
    so the pointer stays hidden or stationary rather than jumping sequentially by word count.
    """
    if not elements:
        return None, None
    s_low = str(spoken_text or "").lower()
    s_toks = _semantic_tokens(s_low)
    if not s_toks:
        return None, None

    bbox_map = {t.target_element_id: t.bbox for t in targets if t.bbox is not None}
    for el in elements:
        if el.bbox is not None and el.element_id not in bbox_map:
            bbox_map[el.element_id] = el.bbox

    best_id: Optional[str] = None
    best_score = 0.0

    for el in elements:
        el_text = " ".join([el.title or "", el.caption or "", el.content or "", " ".join(" ".join(r) for r in (el.rows or [])[:3])])
        e_toks = _semantic_tokens(el_text)
        overlap = len(s_toks & e_toks)
        score = float(overlap)

        # Explicit visual intent boosts when explanation actually discusses equations/figures/tables/charts/diagrams
        if el.kind == "equation" and re.search(r"\b(equation|formula|relation|derive|derivation|expression|symbol|term|ratio|equals)\b", s_low):
            score += 2.2
        elif el.kind == "image" and re.search(r"\b(figure|diagram|picture|plot|image|schematic|illustration|specimen|graph)\b", s_low):
            score += 2.2
        elif el.kind == "table" and re.search(r"\b(table|column|row|compare|comparison|parameter|measured values)\b", s_low):
            score += 2.0
        elif el.kind == "chart" and re.search(r"\b(chart|bar|line|trend|peak|curve|spectrum)\b", s_low):
            score += 2.0
        elif el.kind == "diagram" and re.search(r"\b(flow|step|pipeline|stage|architecture|block|arrow)\b", s_low):
            score += 1.6
        elif el.kind == "heading" and re.search(r"\b(topic|objective|introduce|welcome|overview|slide)\b", s_low):
            score += 1.1

        # Reward equation/variable symbols matching directly (e.g. V = I * R -> V, I, R, Y(w), B(w))
        if el.kind == "equation" and overlap == 0:
            sym_hits = [sym for sym in re.findall(r"\b[A-Za-z][A-Za-z0-9_]{0,3}\b", el.content or "") if sym.lower() in s_low]
            if len(sym_hits) >= 2:
                score += 1.4

        if score > best_score:
            best_score = score
            best_id = el.element_id

    if best_id and best_score >= 1.5:
        return best_id, bbox_map.get(best_id)
    return None, None


VALID_BOARD_ACTIONS: set[str] = {
    "heading", "write_note", "equation_step", "example", "diagram", "callout", "hold", "none",
}
VALID_POINTER_SURFACES: set[str] = {"board", "slide", "none"}

_LEADING_GREETING_RE = re.compile(
    r"^\s*(?:welcome\s+back(?:\s+(?:everyone|students|class|all|again))?(?:\s+to\s+[^.!?:]+)?|"
    r"welcome\s+(?:everyone|students|class|all)(?:\s+to\s+[^.!?:]+)?|"
    r"welcome\s+to\s+(?:slide\s+\d+|this\s+(?:slide|session|lecture|lesson)|our\s+(?:next\s+)?(?:slide|session|lecture)|anna\s+garrf(?:\s+ai)?)[^.!?:]*|"
    r"(?:hello|hi|hey)(?:\s+(?:everyone|students|class|all|again))?(?:\s*[!.,—:-]+)|"
    r"good\s+(?:morning|afternoon|evening)(?:\s+(?:everyone|students|class|all))?|"
    r"(?:let\s+me\s+)?(?:introduce\s+myself|re-?introduce\s+myself)[^.!?:]*|"
    r"(?:i\s+am|this\s+is)\s+(?:prof(?:essor)?\.?\s+)?(?:anna|garrf[- ]anna)(?:\s+ai)?|"
    r"today\s+we\s+(?:are\s+going\s+to|will)\s+(?:learn|discuss|explore|look\s+at)\s+(?:about\s+)?)"
    r"[,!.:;\-\u2014\s]*",
    re.IGNORECASE,
)


def strip_repetitive_greetings(text: str, is_opening_slide: bool) -> str:
    """Deterministically remove redundant greetings on mid-lecture slides without touching quotes."""
    s = (text or "").strip()
    if is_opening_slide or not s or s[0] in ('"', "'", "\u201c", "\u2018"):
        return s
    cleaned = s
    for _ in range(3):
        m = _LEADING_GREETING_RE.match(cleaned)
        if m and m.end() < len(cleaned) - 8:
            cleaned = cleaned[m.end():].lstrip()
        else:
            break
    if cleaned and cleaned[0].islower():
        cleaned = cleaned[0].upper() + cleaned[1:]
    return cleaned or s


def _make_concise_board_note(text: str, max_words: int = 14) -> str:
    """Compress a spoken line or bullet into a concise chalkboard phrase."""
    t = re.sub(r"\s+", " ", str(text or "")).strip(" •-\t")
    if not t:
        return ""
    words = t.split()
    if len(words) <= max_words:
        return t
    return " ".join(words[:max_words]).rstrip(".,;:")


def _segments_to_actions(
    slide: TeachingSlide,
) -> tuple[list[NarrationSegment], list[TeachingAction], str]:
    segs: list[NarrationSegment] = []
    actions: list[TeachingAction] = []
    valid_ids = {el.element_id: el for el in slide.visual_elements}
    target_bbox_map = {t.target_element_id: t.bbox for t in slide.pointer_targets if t.bbox is not None}
    is_opening = (slide.slide_number == 1)

    for idx, seg in enumerate(slide.narration_segments, 1):
        explicit_id = seg.target_element_id if (seg.target_element_id and seg.target_element_id in valid_ids) else None
        if explicit_id:
            target = explicit_id
            bbox = seg.bbox or valid_ids[explicit_id].bbox or target_bbox_map.get(explicit_id)
        elif seg.bbox is not None:
            target = seg.target_element_id
            bbox = seg.bbox
        else:
            target, bbox = _match_semantic_target(seg.spoken_text, slide.visual_elements, slide.pointer_targets)

        default_pose: AvatarPose = "point" if target else "explain"
        pose: AvatarPose = seg.pose if seg.pose in VALID_POSES else default_pose
        spoken = strip_repetitive_greetings(seg.spoken_text.strip(), is_opening_slide=is_opening)

        b_action = seg.board_action if seg.board_action in VALID_BOARD_ACTIONS else "write_note"
        b_note = (seg.board_note or "").strip()
        if not b_note and target and target in valid_ids:
            vel = valid_ids[target]
            if vel.kind == "heading":
                b_action = "heading"
                b_note = _make_concise_board_note(vel.content or slide.title, 10)
            elif vel.kind == "equation":
                b_action = "equation_step"
                b_note = vel.content[:90]
            elif vel.kind == "callout":
                b_action = "example"
                b_note = _make_concise_board_note(vel.content, 16)
            elif vel.kind == "bullet":
                b_action = "write_note"
                b_note = _make_concise_board_note(vel.content, 15)
            elif vel.kind in ("image", "diagram", "table", "chart"):
                b_action = "diagram"
                b_note = _make_concise_board_note(vel.caption or vel.title or vel.content, 12)
        elif not b_note:
            b_action = "none"

        raw_surf = seg.pointer_surface if seg.pointer_surface in VALID_POINTER_SURFACES else "none"
        if target is None and bbox is None and b_action in ("none", "hold"):
            p_surface = "none"
        elif bbox is not None and (raw_surf == "slide" or (slide.preserved_original and target in valid_ids and valid_ids[target].kind in ("image", "chart", "table", "diagram", "equation"))):
            p_surface = "slide"
        elif raw_surf == "slide" and slide.preserved_original and target is not None:
            p_surface = "slide"
        elif target is not None or b_note:
            p_surface = "board" if raw_surf != "none" else "none"
        else:
            p_surface = "none"

        clean_seg = NarrationSegment(
            segment_id=seg.segment_id or f"{slide.slide_id}_seg{idx}",
            spoken_text=spoken,
            board_note=b_note,
            board_action=b_action,  # type: ignore[arg-type]
            pointer_surface=p_surface,  # type: ignore[arg-type]
            target_element_id=target,
            bbox=bbox,
            pose=pose,
            pause_ms=seg.pause_ms,
        )
        segs.append(clean_seg)
        if p_surface != "none" and (target or bbox is not None):
            actions.append(TeachingAction(action_type="point", target_element_id=target, pose=pose, pause_ms=120))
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
        actions.append(
            TeachingAction(
                action_type="transition",
                pose="appreciate",
                pause_ms=300,
                caption=slide.transition_text,
            )
        )

    full_narration = " ".join(s.spoken_text for s in segs).strip()
    return segs, actions, full_narration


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


def _should_trip_breaker(exc: Exception, consecutive_failures: int) -> bool:
    """Stop hammering an external provider after auth/bad-request/rate-limit or repeated failures."""
    if isinstance(exc, ProviderError) and exc.status_code in (400, 401, 403, 404, 429):
        return True
    return consecutive_failures >= 2


def _build_document_outline(doc: DocumentIR) -> str:
    lines: list[str] = [f"Title: {doc.title} ({doc.file_type.upper()}, {doc.total_pages} pages/slides)"]
    for p in doc.pages[:40]:
        snippet = re.sub(r"\s+", " ", p.text)[:240]
        extras = []
        if p.equations:
            extras.append(f"{len(p.equations)} eq")
        if p.tables:
            extras.append(f"{len(p.tables)} tbl")
        if p.images:
            extras.append(f"{len(p.images)} img")
        if p.speaker_notes:
            extras.append("notes")
        tag = f" [{' ,'.join(extras)}]" if extras else ""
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


def _deterministic_slide_from_page(
    slide_num: int,
    total_slides: int,
    title: str,
    layout: LayoutType,
    pages: list[DocumentPageOrSlide],
    req: LessonGenerateRequest,
    preserved_original: bool = False,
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
            tables.append(tbl.rows[:18])
        if p.speaker_notes and not notes:
            notes = p.speaker_notes

    bullets = _clean_bullets(combined_lines, limit=4) or [f"Core concept from page/slide {', '.join(map(str, src_refs))}."]
    diag_nodes: list[str] = []
    for p in pages:
        if getattr(p, "diagram_groups", None):
            diag_nodes = list(p.diagram_groups[0][:6])
            break
    if not diag_nodes and layout in ("process_flowchart", "architecture_diagram", "timeline"):
        diag_nodes = [b[:38] for b in bullets[:4]]

    example = notes if notes else ""
    chart: Optional[ChartSpec] = None
    for p in pages:
        if getattr(p, "charts", None):
            c0 = p.charts[0]
            chart = ChartSpec(
                title=c0.title,
                chart_type=c0.chart_type,
                categories=c0.categories,
                series_name=c0.series_name,
                values=c0.values,
            )
            break
    if chart is None and (layout == "data_chart" or (tables and len(tables[0]) >= 3)):
        chart = _chart_from_tables(tables, title)

    elements, targets = _build_visual_elements_for_slide(
        sid, title, bullets, equations[:3], tables[:1], diag_nodes, example, pages=pages
    )
    if any(el.kind == "image" for el in elements) and layout not in ("comparison_table", "mathematical_derivation", "data_chart"):
        layout = "image_explanation"

    intro_transitions = [
        f"Building on the previous idea, let us examine {title}.",
        f"Next, let us unpack how {title} works in practice.",
        f"Turning to {title}, notice the core principle behind it.",
        f"Now let us connect what we saw to {title}.",
    ]
    intro = (
        f"In this lecture, we begin with {title} and explore why it matters conceptually."
        if slide_num == 1
        else intro_transitions[(slide_num - 2) % len(intro_transitions)]
    )
    raw_segs = [NarrationSegment(segment_id=f"{sid}_seg1", spoken_text=intro, board_note=title[:80], board_action="heading", pointer_surface="board", target_element_id=f"{sid}_heading", pose="welcome" if slide_num == 1 else "explain")]
    for bi, b in enumerate(bullets, 1):
        raw_segs.append(
            NarrationSegment(
                segment_id=f"{sid}_seg{bi+1}",
                spoken_text=f"Key idea here: {b}",
                board_note=_make_concise_board_note(b, 14),
                board_action="write_note",
                pointer_surface="board",
                target_element_id=f"{sid}_b{bi}",
                pose="point" if bi % 2 == 1 else "explain",
            )
        )
    img_els = [el for el in elements if el.kind == "image"]
    if img_els:
        first_img = img_els[0]
        raw_segs.append(
            NarrationSegment(
                segment_id=f"{sid}_seg_img",
                spoken_text=f"Examine {first_img.caption or first_img.title} carefully, paying attention to every component and label.",
                board_note=_make_concise_board_note(first_img.caption or first_img.title, 12),
                board_action="diagram",
                pointer_surface=("slide" if first_img.bbox is not None else "board"),
                target_element_id=first_img.element_id,
                bbox=first_img.bbox,
                pose="point",
            )
        )
    if equations:
        raw_segs.append(
            NarrationSegment(
                segment_id=f"{sid}_seq_eq",
                spoken_text=f"Look at the mathematical relation {equations[0]}, which links the governing quantities cleanly.",
                board_note=equations[0][:90],
                board_action="equation_step",
                pointer_surface="board",
                target_element_id=f"{sid}_eq1",
                pose="point",
            )
        )
    if notes and preserved_original:
        raw_segs.append(
            NarrationSegment(
                segment_id=f"{sid}_seq_notes",
                spoken_text=f"As highlighted in the speaker notes: {notes}",
                board_note=_make_concise_board_note(notes, 14),
                board_action="write_note",
                pointer_surface="board",
                target_element_id=f"{sid}_ex1" if example else f"{sid}_heading",
                pose="emphasize",
            )
        )

    if preserved_original and pages:
        p0 = pages[0]
        if getattr(p0, "regions", None):
            existing_ids = {el.element_id for el in elements}
            for reg in p0.regions[:16]:
                rid = str(reg.get("element_id") or "")
                rbbox_raw = reg.get("bbox")
                if not rid or rid in existing_ids or not isinstance(rbbox_raw, dict):
                    continue
                from ..schemas.documents import BoundingBox
                try:
                    rbbox = BoundingBox(**rbbox_raw)
                except Exception:
                    continue
                rkind = reg.get("kind") if reg.get("kind") in ("heading", "bullet", "equation", "table", "chart", "diagram", "image") else "bullet"
                rlabel = str(reg.get("label") or "")[:90]
                elements.append(
                    VisualElement(
                        element_id=rid,
                        kind=rkind,  # type: ignore[arg-type]
                        title=rlabel,
                        content=str(reg.get("text") or rlabel)[:300],
                        bbox=rbbox,
                        page_or_slide=p0.number,
                    )
                )
                targets.append(PointerTarget(target_element_id=rid, label=rlabel[:60], bbox=rbbox))
                existing_ids.add(rid)
            # Attach real bbox-anchored left-slide visual pointer segments for tables/charts on preserved PPTX
            for reg_el in [e for e in elements if e.bbox is not None and e.kind in ("chart", "table")]:
                if any(s.target_element_id == reg_el.element_id for s in raw_segs):
                    continue
                raw_segs.append(
                    NarrationSegment(
                        segment_id=f"{sid}_seg_{reg_el.kind}_{len(raw_segs)+1}",
                        spoken_text=f"Look at the {reg_el.kind} on the presentation slide ({reg_el.title or reg_el.kind}) to see how the data supports this point.",
                        board_note=_make_concise_board_note(reg_el.title or f"Key {reg_el.kind}", 12),
                        board_action="diagram",
                        pointer_surface="slide",
                        target_element_id=reg_el.element_id,
                        bbox=reg_el.bbox,
                        pose="point",
                    )
                )

    transition = (
        f"Next, let us build on {title} as we move to the following topic."
        if slide_num < total_slides
        else "Let us pause here and summarize what we learned in this lesson."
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
        slide_render_url=(pages[0].slide_render_url if preserved_original and pages else ""),
    )
    segs, actions, full_narr = _segments_to_actions(slide)
    slide.narration_segments = segs
    slide.teaching_actions = actions
    slide.teacher_narration = full_narr
    if not slide.speaker_notes:
        slide.speaker_notes = full_narr
    return slide


def _split_dense_table_slides(slide: TeachingSlide, req: LessonGenerateRequest) -> list[TeachingSlide]:
    """Divide oversized tables across consecutive slides repeating the header row so no rows are lost."""
    if not slide.tables or len(slide.tables[0]) <= 6:
        return [slide]
    full_rows = slide.tables[0]
    header = full_rows[0]
    data_rows = full_rows[1:]
    chunk_size = 5
    if len(data_rows) <= chunk_size:
        return [slide]

    chunks = [data_rows[i : i + chunk_size] for i in range(0, min(len(data_rows), 15), chunk_size)]
    out: list[TeachingSlide] = []
    for part_i, chunk in enumerate(chunks, 1):
        part_rows = [header] + chunk
        if part_i == 1:
            s_copy = slide.model_copy(deep=True)
            s_copy.title = f"{slide.title} (Part 1/{len(chunks)})"
            s_copy.tables = [part_rows]
            for ve in s_copy.visual_elements:
                if ve.kind == "table":
                    ve.rows = part_rows
            out.append(s_copy)
        else:
            cont_id = f"{slide.slide_id}_p{part_i}"
            cont_bullets = [f"Continuation of table data (rows {((part_i - 1) * chunk_size) + 1}–{((part_i - 1) * chunk_size) + len(chunk)})."]
            els, targs = _build_visual_elements_for_slide(
                cont_id, f"{slide.title} (Part {part_i}/{len(chunks)})", cont_bullets, [], [part_rows], [], ""
            )
            cont_slide = TeachingSlide(
                slide_id=cont_id,
                slide_number=slide.slide_number,
                title=f"{slide.title} (Part {part_i}/{len(chunks)})",
                learning_objective=slide.learning_objective,
                source_refs=list(slide.source_refs),
                layout_type="comparison_table",
                visible_bullets=cont_bullets,
                visual_elements=els,
                tables=[part_rows],
                narration_segments=[
                    NarrationSegment(
                        segment_id=f"{cont_id}_seg1",
                        spoken_text=f"Continuing with {slide.title}, part {part_i} of {len(chunks)}, notice the remaining rows under the same column headings.",
                        target_element_id=f"{cont_id}_tbl1",
                        pose="point",
                    )
                ],
                pointer_targets=targs,
                preserved_original=slide.preserved_original,
            )
            segs, actions, full_narr = _segments_to_actions(cont_slide)
            cont_slide.narration_segments, cont_slide.teaching_actions, cont_slide.teacher_narration = segs, actions, full_narr
            cont_slide.speaker_notes = full_narr
            out.append(cont_slide)
    return out


async def generate_lesson_plan(
    doc: DocumentIR,
    req: LessonGenerateRequest,
    job: Optional[JobRecord] = None,
    provider_override: Optional[AIProvider] = None,
) -> LessonPlan:
    """Execute staged lesson planning for Workflow A (PDF/DOCX) and Workflow B (PPTX)."""
    lesson_id = f"les_{uuid.uuid4().hex[:10]}"
    workflow = "pptx_teaching" if doc.file_type == "pptx" else "pdf_to_ppt"
    warnings: list[str] = list(doc.extraction_warnings)
    page_map = {p.number: p for p in doc.pages}

    adapter: Optional[AIProvider] = provider_override
    if adapter is None and req.config is not None:
        adapter = create_provider(req.config)
    elif adapter is None and not req.allow_deterministic_fallback:
        raise ProviderError("No AI provider configured for lesson generation.", status_code=400)

    provider_label = (
        f"{adapter.config.provider}:{adapter.config.model or adapter.config.profile_id or 'default'}"
        if adapter
        else "deterministic_structured_planner"
    )
    model_profile_used = (
        adapter.config.profile_id
        if adapter and adapter.config.mode == "garrf_anna_ai"
        else (adapter.config.model or adapter.config.provider if adapter else "deterministic_structured")
    )
    compact_mode = bool(
        adapter
        and adapter.config.mode == "garrf_anna_ai"
        and get_model_profile(adapter.config.profile_id).prompt_compact_mode
    )
    ctx_limit = 850 if compact_mode else 1400

    cache_sig = lesson_store.compute_signature(
        {
            "doc_checksum": doc.checksum or doc.doc_id,
            "workflow": workflow,
            "provider_label": provider_label,
            "profile_id": model_profile_used,
            "audience_level": req.audience_level,
            "teaching_style": req.teaching_style,
            "teaching_depth": req.teaching_depth,
            "target_slide_count": req.target_slide_count,
            "theme": req.theme,
            "preparation_strategy": req.preparation_strategy,
            "language": req.language,
            "math_depth": req.math_depth,
            "lecture_title": (req.lecture_title or "").strip(),
            "custom_instructions": (req.custom_instructions or "").strip(),
            "schema_version": "2.2",
        }
    )
    if not req.bypass_cache:
        cached_plan = lesson_store.get_by_signature(req.session_id, cache_sig)
        if cached_plan is not None:
            if job:
                job.stage = "ready"
                job.completed_slides = len(cached_plan.slides)
                job.total_slides = len(cached_plan.slides)
                job.progress = 100
                job.eta_seconds = 0.0
                job.message = f"Loaded cached lecture package ({len(cached_plan.slides)} slides)."
            return cached_plan

    # Workflow B: Uploaded PPTX — strictly preserve original slide order & content, generate AI teaching scripts
    if workflow == "pptx_teaching":
        if job:
            job.stage = "reading_document"
            job.total_slides = len(doc.pages)
            job.progress = 12
            job.message = f"Reading uploaded PPTX ({doc.total_pages} slides)…"

        outline = _build_document_outline(doc)
        slides: list[TeachingSlide] = []
        total = max(1, len(doc.pages))
        ai_limit = min(3, total) if req.preparation_strategy == "quick_start" else total
        consecutive_ai_failures = 0

        for idx, p in enumerate(doc.pages, 1):
            if job:
                job.update_slide_progress(
                    completed=idx - 1,
                    total=total,
                    stage="preparing_explanations",
                    message=f"Preparing explanations for Slide {idx}/{total}…",
                )

            base_slide = _deterministic_slide_from_page(
                idx, total, p.title or f"Slide {idx}", "image_explanation" if p.images else "concept_intro",
                [p], req, preserved_original=True
            )
            prev_title = doc.pages[idx - 2].title if idx > 1 else "Course Introduction"
            next_title = doc.pages[idx].title if idx < len(doc.pages) else "Lesson Wrap-Up"
            if adapter and idx <= ai_limit:
                try:
                    avail_targets = [
                        {"id": el.element_id, "kind": el.kind, "has_bbox": el.bbox is not None, "label": (el.title or el.caption or el.content)[:70]}
                        for el in base_slide.visual_elements[:12]
                    ]
                    prev_taught = "; ".join(s.title for s in slides[-3:]) or "None (opening slide)"
                    raw_slide = await _bounded_json_call(
                        adapter,
                        [
                            ChatMessage(role="system", content=PROFESSOR_SYSTEM_PROMPT),
                            ChatMessage(
                                role="user",
                                content=(
                                    f"Whole Presentation Outline:\n{outline[:2400 if compact_mode else 4500]}\n\n"
                                    f"Continuity: Slide {idx}/{total} ('{p.title}') | Previously taught: {prev_taught} | Next: '{next_title}'.\n"
                                    f"{'This is Slide 1: you may briefly welcome students once.' if idx == 1 else 'NO greeting, NO welcome, NO re-introduction! Bridge naturally from the previous slide.'}\n"
                                    f"Preserve the original slide on the LEFT; write concise progressive chalkboard notes (`board_note`, ≤14 words) on the RIGHT that EXPLAIN (never duplicate) the slide.\n"
                                    f"Slide Text:\n{p.text[:ctx_limit]}\n"
                                    f"Speaker Notes:\n{p.speaker_notes[:500]}\n"
                                    f"Available visual targets (use `pointer_surface`='slide' with matching bbox target, 'board' for newly written note, or 'none'): {avail_targets}\n"
                                    f"{style_guidance(req)}"
                                ),
                            ),
                        ],
                        SLIDE_JSON_SCHEMA,
                    )
                    nar_list = [
                        NarrationSegment(
                            segment_id=f"{base_slide.slide_id}_seg{si}",
                            spoken_text=str(item.get("spoken_text", "")).strip(),
                            board_note=str(item.get("board_note", "")).strip()[:160],
                            board_action=(item.get("board_action") if item.get("board_action") in VALID_BOARD_ACTIONS else "write_note"),  # type: ignore[arg-type]
                            pointer_surface=(item.get("pointer_surface") if item.get("pointer_surface") in VALID_POINTER_SURFACES else "board"),  # type: ignore[arg-type]
                            target_element_id=(str(item.get("target_element_id")).strip() if item.get("target_element_id") else None),
                            pose=(item.get("pose") if item.get("pose") in VALID_POSES else "explain"),  # type: ignore[arg-type]
                        )
                        for si, item in enumerate(raw_slide.get("narration_segments", []), 1)
                        if str(item.get("spoken_text", "")).strip()
                    ]
                    if nar_list:
                        consecutive_ai_failures = 0
                        base_slide.narration_segments = nar_list
                        base_slide.understanding_question = str(raw_slide.get("understanding_question") or base_slide.understanding_question)
                        base_slide.transition_text = str(raw_slide.get("transition_text") or base_slide.transition_text)
                        segs, actions, full_narr = _segments_to_actions(base_slide)
                        base_slide.narration_segments = segs
                        base_slide.teaching_actions = actions
                        base_slide.teacher_narration = full_narr
                        if not base_slide.speaker_notes:
                            base_slide.speaker_notes = full_narr
                except Exception as exc:
                    if not req.allow_deterministic_fallback:
                        raise
                    consecutive_ai_failures += 1
                    warnings.append(f"Slide {idx} used fallback script: {exc}")
                    if _should_trip_breaker(exc, consecutive_ai_failures):
                        warnings.append(f"Stopped retrying external AI after Slide {idx} error; completed remaining slides offline.")
                        adapter = None

            slides.append(base_slide)

        plan = LessonPlan(
            lesson_id=lesson_id,
            session_id=req.session_id,
            source_doc_id=doc.doc_id,
            source_filename=doc.filename,
            source_file_type=doc.file_type,
            doc_checksum=doc.checksum,
            workflow="pptx_teaching",
            generation_mode="preserved_pptx",
            lesson_title=(req.lecture_title or "").strip() or doc.title,
            audience_level=req.audience_level,
            teaching_style=req.teaching_style,
            theme=req.theme,
            custom_instructions=(req.custom_instructions or "").strip(),
            preparation_strategy=req.preparation_strategy,
            model_profile=model_profile_used,
            learning_objectives=[f"Master concepts in {doc.title}"],
            chapters=[ChapterPlan(chapter_id="ch_1", title=doc.title, slide_numbers=[s.slide_number for s in slides])],
            source_coverage_pages=[p.number for p in doc.pages],
            total_pages_or_slides=len(doc.pages),
            estimated_duration_minutes=max(5, len(slides) * 2),
            slides=slides,
            provider_used=provider_label,
            warnings=warnings,
        )
        if req.preparation_strategy == "fully_prepared":
            if job:
                job.stage = "preparing_narration"
                job.message = "Pre-preparing narration segments and pointer timeline for all slides…"
            prepare_lesson_narration(plan)
            plan.prepared_slides_count = len(slides)
        elif req.preparation_strategy == "balanced":
            for s in slides[: min(3, len(slides))]:
                prepare_slide_narration(s)
            plan.prepared_slides_count = len(slides)
        else:
            for s in slides[: min(3, len(slides))]:
                prepare_slide_narration(s)
            plan.prepared_slides_count = min(3, len(slides))
        lesson_store.save(plan, signature=cache_sig)
        return plan

    # Workflow A: PDF / DOCX / TXT -> Hierarchical Outline -> Lesson Plan -> Designed Teaching Slides
    if job:
        job.stage = "understanding_concepts"
        job.progress = 12
        job.message = f"Understanding document concepts ({doc.total_pages} pages)…"

    outline = _build_document_outline(doc)
    desired_slides = req.target_slide_count or min(12, max(4, len(doc.pages) + 2))
    plan_json: Optional[dict[str, Any]] = None
    consecutive_pdf_failures = 0

    if adapter:
        try:
            plan_json = await _bounded_json_call(
                adapter,
                [
                    ChatMessage(role="system", content=PROFESSOR_SYSTEM_PROMPT),
                    ChatMessage(
                        role="user",
                        content=(
                            f"Create a structured university lesson plan for this document.\n"
                            f"{style_guidance(req)}\n"
                            f"Target approximately {desired_slides} teaching slides (including a learning objectives slide and summary/quiz).\n"
                            f"Vary layout_type across slides using: learning_objectives, concept_intro, definition_card, two_column, comparison_table, process_flowchart, mathematical_derivation, worked_example, image_explanation, data_chart, summary, quiz.\n\n"
                            f"Document Outline:\n{outline}"
                        ),
                    ),
                ],
                PLAN_JSON_SCHEMA,
            )
            consecutive_pdf_failures = 0
        except Exception as exc:
            if not req.allow_deterministic_fallback:
                raise
            consecutive_pdf_failures += 1
            warnings.append(f"Lesson plan AI fallback used: {exc}")
            if _should_trip_breaker(exc, consecutive_pdf_failures):
                warnings.append("External AI unavailable/invalid; using offline structural planner for slides.")
                adapter = None

    # Normalize or construct deterministic slide outline
    slides_spec: list[dict[str, Any]] = []
    if plan_json and isinstance(plan_json.get("slide_plan"), list) and plan_json["slide_plan"]:
        lesson_title = str(plan_json.get("lesson_title") or doc.title)
        prerequisites = [str(x) for x in plan_json.get("prerequisites", [])][:6]
        objectives = [str(x) for x in plan_json.get("learning_objectives", [])][:6] or [f"Understand key principles of {doc.title}"]
        for idx, item in enumerate(plan_json["slide_plan"][:20], 1):
            raw_lay = str(item.get("layout_type") or "concept_intro")
            lay: LayoutType = raw_lay if raw_lay in VALID_LAYOUTS else "concept_intro"  # type: ignore[assignment]
            srcs = [int(n) for n in item.get("source_pages", []) if int(n) in page_map] or [doc.pages[min(idx - 1, len(doc.pages) - 1)].number]
            slides_spec.append(
                {
                    "title": str(item.get("title") or f"Topic {idx}"),
                    "layout": lay,
                    "pages": srcs,
                    "objective": str(item.get("learning_objective") or ""),
                }
            )
    else:
        lesson_title = doc.title
        prerequisites = ["Foundational engineering mathematics and physics"]
        objectives = [f"Explain core concepts of {doc.title}", "Interpret key equations, tables, and real-world applications"]

        slides_spec.append({"title": f"{doc.title} — Learning Objectives", "layout": "learning_objectives", "pages": [1], "objective": objectives[0]})
        prev_lay = "learning_objectives"
        for i, p in enumerate(doc.pages[: max(1, desired_slides - 2)], 2):
            lay = _pick_layout(i, desired_slides, p, prev_lay)
            prev_lay = lay
            slides_spec.append({"title": p.title or f"Section {p.number}", "layout": lay, "pages": [p.number], "objective": f"Understand {p.title}"})
        slides_spec.append({"title": "Summary & Key Takeaways", "layout": "summary", "pages": [p.number for p in doc.pages[:3]], "objective": "Synthesize lesson concepts"})

    # Stage 2: Generate slide content & professor narration
    slides: list[TeachingSlide] = []
    total_s = len(slides_spec)
    covered_pages: set[int] = set()

    # Title slide first
    title_slide = TeachingSlide(
        slide_id="sl_00_title",
        slide_number=1,
        title=lesson_title,
        learning_objective=objectives[0] if objectives else "",
        source_refs=[1],
        layout_type="title_slide",
        visible_bullets=objectives[:3],
        visual_elements=[
            VisualElement(element_id="sl_00_heading", kind="heading", content=lesson_title),
            *[VisualElement(element_id=f"sl_00_b{i}", kind="bullet", content=o) for i, o in enumerate(objectives[:3], 1)],
        ],
        narration_segments=[
            NarrationSegment(
                segment_id="sl_00_seg1",
                spoken_text=f"Welcome to Anna GARRF AI. Today we will explore {lesson_title} step by step, starting from physical intuition before diving into formal analysis.",
                target_element_id="sl_00_heading",
                pose="welcome",
            )
        ],
        transition_text="Let us begin by looking at our learning roadmap.",
    )
    s0, a0, n0 = _segments_to_actions(title_slide)
    title_slide.narration_segments, title_slide.teaching_actions, title_slide.teacher_narration = s0, a0, n0
    title_slide.speaker_notes = n0
    slides.append(title_slide)

    ai_slide_limit = min(3, total_s + 1) if req.preparation_strategy == "quick_start" else (total_s + 1)

    for idx, spec in enumerate(slides_spec, 2):
        if job:
            job.update_slide_progress(
                completed=idx - 1,
                total=total_s + 1,
                stage="generating_presentation",
                message=f"Preparing slide {idx}/{total_s + 1}: {spec['title']}…",
            )

        src_pages = [page_map[n] for n in spec["pages"] if n in page_map] or [doc.pages[0]]
        covered_pages.update(p.number for p in src_pages)
        slide = _deterministic_slide_from_page(
            idx, total_s + 1, spec["title"], spec["layout"], src_pages, req, preserved_original=False
        )
        if spec.get("objective"):
            slide.learning_objective = spec["objective"]

        prev_title = slides[-1].title if slides else lesson_title
        next_title = slides_spec[idx - 1]["title"] if (idx - 1) < len(slides_spec) else "Lesson Conclusion"

        if adapter and idx <= ai_slide_limit:
            src_context = "\n\n".join(f"[Page {p.number} — {p.title}]\n{p.text[:ctx_limit]}" for p in src_pages)
            avail_targets = [
                {"id": el.element_id, "kind": el.kind, "has_bbox": el.bbox is not None, "label": (el.title or el.caption or el.content)[:70]}
                for el in slide.visual_elements[:12]
            ]
            prev_taught_summary = "; ".join(s.title for s in slides[-3:]) or lesson_title
            try:
                raw_s = await _bounded_json_call(
                    adapter,
                    [
                        ChatMessage(role="system", content=PROFESSOR_SYSTEM_PROMPT),
                        ChatMessage(
                            role="user",
                            content=(
                                f"Lesson Title: {lesson_title}\n"
                                f"Continuity: Slide #{idx} ('{spec['title']}', Layout: {spec['layout']}) | Previously taught: {prev_taught_summary} | Next: '{next_title}'\n"
                                f"NO greeting, NO welcome, NO re-introduction! Start by connecting naturally from the previous topic.\n"
                                f"{style_guidance(req)}\n\n"
                                f"Source Evidence:\n{src_context}\n\n"
                                f"Available visual targets (set `target_element_id` ONLY when explaining that element; use `pointer_surface`='board' for newly written note, 'slide' for source visual, or 'none'): {avail_targets}\n\n"
                                "Produce concise, readable visible_bullets (3-5 short points), equations, optional diagram_nodes, practical_example, understanding_question, transition_text, and 3-5 warm professor-like `narration_segments`. Each segment MUST pair rich explanatory `spoken_text` (NOT reading bullets verbatim!) with a crisp `board_note` (≤14 words) written progressively on the green blackboard."
                            ),
                        ),
                    ],
                    SLIDE_JSON_SCHEMA,
                )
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
                    slide.transition_text = str(raw_s["transition_text"])

                els, targs = _build_visual_elements_for_slide(
                    slide.slide_id, slide.title, slide.visible_bullets, slide.equations,
                    slide.tables, slide.diagram_nodes, slide.practical_example, pages=src_pages
                )
                slide.visual_elements = els
                slide.pointer_targets = targs

                ai_segs = [
                    NarrationSegment(
                        segment_id=f"{slide.slide_id}_seg{si}",
                        spoken_text=str(it.get("spoken_text", "")).strip(),
                        board_note=str(it.get("board_note", "")).strip()[:160],
                        board_action=(it.get("board_action") if it.get("board_action") in VALID_BOARD_ACTIONS else "write_note"),  # type: ignore[arg-type]
                        pointer_surface=(it.get("pointer_surface") if it.get("pointer_surface") in VALID_POINTER_SURFACES else "board"),  # type: ignore[arg-type]
                        target_element_id=(str(it.get("target_element_id")).strip() if it.get("target_element_id") else None),
                        pose=(it.get("pose") if it.get("pose") in VALID_POSES else "explain"),  # type: ignore[arg-type]
                    )
                    for si, it in enumerate(raw_s.get("narration_segments", []), 1)
                    if str(it.get("spoken_text", "")).strip()
                ]
                if ai_segs:
                    consecutive_pdf_failures = 0
                    slide.narration_segments = ai_segs
                    segs, actions, full_narr = _segments_to_actions(slide)
                    slide.narration_segments = segs
                    slide.teaching_actions = actions
                    slide.teacher_narration = full_narr
                    slide.speaker_notes = full_narr
            except Exception as exc:
                if not req.allow_deterministic_fallback:
                    raise
                consecutive_pdf_failures += 1
                warnings.append(f"Slide {idx} used deterministic fallback: {exc}")
                if _should_trip_breaker(exc, consecutive_pdf_failures):
                    warnings.append(f"Stopped retrying external AI after Slide {idx} error; completed remaining slides offline.")
                    adapter = None

        slides.extend(_split_dense_table_slides(slide, req))

    for seq_i, sl_item in enumerate(slides, 1):
        sl_item.slide_number = seq_i

    # Check source coverage
    missing_pages = [p.number for p in doc.pages if p.number not in covered_pages]
    if missing_pages:
        warnings.append(f"Source pages not directly mapped to dedicated slides: {missing_pages[:10]}")

    plan = LessonPlan(
        lesson_id=lesson_id,
        session_id=req.session_id,
        source_doc_id=doc.doc_id,
        source_filename=doc.filename,
        source_file_type=doc.file_type,
        doc_checksum=doc.checksum,
        workflow="pdf_to_ppt",
        generation_mode=("ai_generated" if adapter is not None else "structured_fallback"),
        lesson_title=(req.lecture_title or "").strip() or lesson_title,
        audience_level=req.audience_level,
        teaching_style=req.teaching_style,
        theme=req.theme,
        custom_instructions=(req.custom_instructions or "").strip(),
        preparation_strategy=req.preparation_strategy,
        model_profile=model_profile_used,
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
        estimated_duration_minutes=req.duration_minutes,
        slides=slides,
        provider_used=provider_label,
        warnings=warnings,
    )
    if req.preparation_strategy == "fully_prepared":
        if job:
            job.stage = "preparing_narration"
            job.progress = 96
            job.message = "Pre-preparing narration, math pronunciation, and pointer targets for uninterrupted playback…"
        prepare_lesson_narration(plan)
        plan.prepared_slides_count = len(slides)
    elif req.preparation_strategy == "balanced":
        for s in slides[: min(3, len(slides))]:
            prepare_slide_narration(s)
        plan.prepared_slides_count = len(slides)
    else:
        for s in slides[: min(3, len(slides))]:
            prepare_slide_narration(s)
        plan.prepared_slides_count = min(3, len(slides))

    if job:
        job.stage = "validating_lecture"
        job.progress = 99
        job.message = "Validating lecture structure and pointer targets…"
    lesson_store.save(plan, signature=cache_sig)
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
    )
    new_slide = _deterministic_slide_from_page(
        old_slide.slide_number, len(lesson.slides), old_slide.title, old_slide.layout_type,
        src_pages, gen_req, preserved_original=old_slide.preserved_original
    )
    if adapter:
        src_ctx = "\n\n".join(f"[Page {p.number}]\n{p.text[:1400]}" for p in src_pages)
        raw_s = await _bounded_json_call(
            adapter,
            [
                ChatMessage(role="system", content=PROFESSOR_SYSTEM_PROMPT),
                ChatMessage(
                    role="user",
                    content=(
                        f"Regenerate Slide #{old_slide.slide_number} ('{old_slide.title}').\n"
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
            new_slide.tables, new_slide.diagram_nodes, new_slide.practical_example, pages=src_pages
        )
        new_slide.visual_elements, new_slide.pointer_targets = els, targs
        ai_segs = [
            NarrationSegment(
                segment_id=f"{new_slide.slide_id}_seg{si}",
                spoken_text=str(it.get("spoken_text", "")).strip(),
                pose=(it.get("pose") if it.get("pose") in VALID_POSES else "explain"),  # type: ignore[arg-type]
            )
            for si, it in enumerate(raw_s.get("narration_segments", []), 1)
            if str(it.get("spoken_text", "")).strip()
        ]
        if ai_segs:
            new_slide.narration_segments = ai_segs
            segs, actions, full_narr = _segments_to_actions(new_slide)
            new_slide.narration_segments, new_slide.teaching_actions, new_slide.teacher_narration = segs, actions, full_narr
            new_slide.speaker_notes = full_narr

    lesson.slides[target_idx] = new_slide
    lesson_store.save(lesson)
    return new_slide


async def explain_slide_variant(
    doc: Optional[DocumentIR],
    lesson: LessonPlan,
    req: ExplainSlideVariantRequest,
    provider_override: Optional[AIProvider] = None,
) -> ExplainSlideVariantResponse:
    """Generate a simpler or deeper on-demand explanation without altering the prepared lecture."""
    cached = lesson_store.get_slide_variant(req.session_id, req.lesson_id, req.slide_id, req.variant)
    if cached:
        return ExplainSlideVariantResponse(
            lesson_id=req.lesson_id,
            slide_id=req.slide_id,
            variant=req.variant,
            explanation=cached["explanation"],
            spoken_text=cached["spoken_text"],
            cached=True,
            provider_used=cached.get("provider_used", "cached"),
        )

    slide = next((s for s in lesson.slides if s.slide_id == req.slide_id), None)
    if slide is None:
        raise KeyError(f"Slide '{req.slide_id}' not found in lesson '{req.lesson_id}'.")

    adapter: Optional[AIProvider] = provider_override
    if adapter is None and req.config is not None:
        adapter = create_provider(req.config)

    explanation = ""
    provider_label = "deterministic_slide_elaboration"

    if adapter:
        src_excerpt = ""
        if doc and slide.source_refs:
            pmap = {p.number: p for p in doc.pages}
            src_excerpt = "\n".join(pmap[n].text[:700] for n in slide.source_refs if n in pmap)
        mode_instr = (
            "Explain this slide more simply using an everyday analogy and plain intuitive language (4-5 short sentences)."
            if req.variant == "simpler"
            else "Explain this slide in greater mathematical/engineering detail, covering underlying assumptions, derivations, and practical tradeoffs (5-7 clear sentences)."
        )
        try:
            text, _ = await adapter.generate_text(
                [
                    ChatMessage(role="system", content=PROFESSOR_SYSTEM_PROMPT),
                    ChatMessage(
                        role="user",
                        content=(
                            f"Slide Title: {slide.title}\n"
                            f"Bullets: {'; '.join(slide.visible_bullets)}\n"
                            f"Equations: {'; '.join(slide.equations)}\n"
                            f"Source Context:\n{src_excerpt}\n\n"
                            f"Task: {mode_instr}"
                        ),
                    ),
                ]
            )
            if text and text.strip():
                explanation = text.strip()
                provider_label = f"{adapter.config.provider}:{adapter.config.model or adapter.config.profile_id or 'default'}"
        except Exception:
            if not req.allow_deterministic_fallback:
                raise

    if not explanation:
        bullets = "; ".join(slide.visible_bullets[:3]) or slide.title
        if req.variant == "simpler":
            explanation = (
                f"In simple terms, '{slide.title}' comes down to this key idea: {bullets}. "
                + (f"Think of it practically as: {slide.practical_example}" if slide.practical_example else "")
            ).strip()
        else:
            eq_part = f" Formally, notice the governing expressions: {'; '.join(slide.equations[:2])}." if slide.equations else ""
            explanation = (
                f"Examining '{slide.title}' in depth: {slide.teacher_narration or bullets}.{eq_part} "
                + (f"Engineering context: {slide.practical_example}" if slide.practical_example else "")
            ).strip()

    spoken = verbalize_math_text(explanation)
    lesson_store.save_slide_variant(
        req.session_id,
        req.lesson_id,
        req.slide_id,
        req.variant,
        {"explanation": explanation, "spoken_text": spoken, "provider_used": provider_label},
    )
    return ExplainSlideVariantResponse(
        lesson_id=req.lesson_id,
        slide_id=req.slide_id,
        variant=req.variant,
        explanation=explanation,
        spoken_text=spoken,
        cached=False,
        provider_used=provider_label,
    )
