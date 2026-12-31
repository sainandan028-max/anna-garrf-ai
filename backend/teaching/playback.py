"""Milestone 5: Academic speech verbalizer, narration segmenter, and playback state store."""
from __future__ import annotations

from collections import OrderedDict
from enum import Enum
import hashlib
import importlib.util
import re
from threading import Lock
from typing import Literal, Optional

from pydantic import BaseModel, Field

from ..schemas.documents import BoundingBox
from ..schemas.lessons import (
    AvatarPose,
    LessonPlan,
    TeachingSlide,
)


class PlaybackStatus(str, Enum):
    IDLE = "idle"
    PREPARING = "preparing"
    SPEAKING = "speaking"
    PAUSED = "paused"
    LISTENING = "listening"
    ANSWERING = "answering"
    TRANSITIONING = "transitioning"
    COMPLETED = "completed"
    ERROR = "error"


class PreparedSegment(BaseModel):
    segment_id: str
    segment_index: int
    raw_text: str
    spoken_text: str
    board_note: str = ""
    board_action: Literal["heading", "write_note", "equation_step", "example", "diagram", "callout", "hold", "none"] = "write_note"
    pointer_surface: Literal["board", "slide", "none"] = "board"
    estimated_duration_ms: int
    pause_ms: int = 250
    target_element_id: Optional[str] = None
    bbox: Optional[BoundingBox] = None
    action_type: Literal["speak", "point", "highlight", "pose", "reveal", "pause", "question", "transition"] = "speak"
    pose: AvatarPose = "explain"
    gesture: str = "teach"


class PreparedSlideNarration(BaseModel):
    slide_id: str
    slide_number: int
    title: str
    spoken_full_text: str
    segments: list[PreparedSegment] = Field(default_factory=list)


class PrepareNarrationRequest(BaseModel):
    session_id: str
    lesson_id: str
    slide_id: Optional[str] = None
    speed: float = Field(default=1.0, ge=0.5, le=2.0)


class PlaybackCheckpoint(BaseModel):
    session_id: str
    lesson_id: str
    status: PlaybackStatus = PlaybackStatus.IDLE
    slide_index: int = 0
    segment_index: int = 0
    speed: float = Field(default=1.0, ge=0.5, le=2.0)
    interrupted_slide_index: Optional[int] = None
    interrupted_segment_index: Optional[int] = None
    last_question: Optional[str] = None


class TTSPrepareRequest(BaseModel):
    text: str
    speed: float = Field(default=1.0, ge=0.5, le=2.0)
    voice: Optional[str] = None
    accent: Literal["IN", "SG", "US", "GB"] = "IN"
    gender: Literal["M", "F"] = "M"


STUDIO_NEURAL_VOICES: dict[tuple[str, str], str] = {
    ("IN", "M"): "en-IN-PrabhatNeural",
    ("IN", "F"): "en-IN-NeerjaExpressiveNeural",
    ("SG", "M"): "en-SG-WayneNeural",
    ("SG", "F"): "en-SG-LunaNeural",
    ("GB", "M"): "en-GB-RyanNeural",
    ("GB", "F"): "en-GB-SoniaNeural",
    ("US", "M"): "en-US-AndrewNeural",
    ("US", "F"): "en-US-AriaNeural",
}

ALLOWED_STUDIO_VOICES: set[str] = set(STUDIO_NEURAL_VOICES.values()) | {"en-IN-NeerjaNeural"}


class _BoundedAudioCache:
    """Thread-safe LRU cache for synthesized studio neural MP3 clips."""

    def __init__(self, max_entries: int = 120) -> None:
        self._lock = Lock()
        self._max = max_entries
        self._items: OrderedDict[str, bytes] = OrderedDict()

    def get(self, key: str) -> Optional[bytes]:
        with self._lock:
            hit = self._items.get(key)
            if hit is not None:
                self._items.move_to_end(key)
            return hit

    def put(self, key: str, data: bytes) -> None:
        if not data:
            return
        with self._lock:
            self._items[key] = data
            self._items.move_to_end(key)
            while len(self._items) > self._max:
                self._items.popitem(last=False)


_studio_audio_cache = _BoundedAudioCache()


def resolve_studio_voice(accent: str = "IN", gender: str = "M", explicit_voice: Optional[str] = None) -> str:
    if explicit_voice and explicit_voice in ALLOWED_STUDIO_VOICES:
        return explicit_voice
    return STUDIO_NEURAL_VOICES.get((accent.upper(), gender.upper()), "en-IN-PrabhatNeural")


async def synthesize_studio_neural_mp3(
    text: str,
    accent: str = "IN",
    gender: str = "M",
    explicit_voice: Optional[str] = None,
    speed: float = 1.0,
    timeout_seconds: float = 12.0,
) -> tuple[bytes, str, bool]:
    """Synthesize natural Indian/international neural speech MP3 via edge-tts (cached)."""
    import asyncio
    import edge_tts

    spoken = verbalize_math_text(text)[:2200].strip()
    if not spoken:
        return b"", resolve_studio_voice(accent, gender, explicit_voice), False
    voice = resolve_studio_voice(accent, gender, explicit_voice)
    pct = int(round((max(0.5, min(2.0, float(speed or 1.0))) - 1.0) * 100))
    rate_str = f"{pct:+d}%"
    ckey = hashlib.sha256(f"{voice}|{rate_str}|{spoken}".encode("utf-8")).hexdigest()[:28]
    cached = _studio_audio_cache.get(ckey)
    if cached:
        return cached, voice, True

    async def _run() -> bytes:
        comm = edge_tts.Communicate(spoken, voice, rate=rate_str)
        chunks: list[bytes] = []
        async for msg in comm.stream():
            if msg.get("type") == "audio" and msg.get("data"):
                chunks.append(msg["data"])
        return b"".join(chunks)

    audio_bytes = await asyncio.wait_for(_run(), timeout=timeout_seconds)
    if audio_bytes:
        _studio_audio_cache.put(ckey, audio_bytes)
    return audio_bytes, voice, False


_GREEK_SPOKEN = {
    "α": "alpha",
    "β": "beta",
    "γ": "gamma",
    "δ": "delta",
    "Δ": "delta",
    "ε": "epsilon",
    "ζ": "zeta",
    "η": "eta",
    "θ": "theta",
    "Θ": "theta",
    "λ": "lambda",
    "Λ": "lambda",
    "μ": "mu",
    "ν": "nu",
    "ξ": "xi",
    "π": "pi",
    "Π": "pi",
    "ρ": "rho",
    "σ": "sigma",
    "Σ": "sigma",
    "τ": "tau",
    "φ": "phi",
    "Φ": "phi",
    "ψ": "psi",
    "ω": "omega",
    "Ω": "omega",
}

_LATEX_COMMAND_MAP = {
    r"\\alpha": "alpha",
    r"\\beta": "beta",
    r"\\gamma": "gamma",
    r"\\delta": "delta",
    r"\\Delta": "delta",
    r"\\epsilon": "epsilon",
    r"\\theta": "theta",
    r"\\lambda": "lambda",
    r"\\mu": "mu",
    r"\\pi": "pi",
    r"\\rho": "rho",
    r"\\sigma": "sigma",
    r"\\Sigma": "summation of",
    r"\\sum": "summation of",
    r"\\int": "integral of",
    r"\\omega": "omega",
    r"\\Omega": "ohm",
    r"\\partial": "partial derivative",
    r"\\nabla": "gradient",
    r"\\infty": "infinity",
    r"\\times": "times",
    r"\\cdot": "dot",
    r"\\approx": "approximately",
    r"\\leq": "less than or equal to",
    r"\\geq": "greater than or equal to",
    r"\\neq": "not equal to",
    r"\\rightarrow": "leads to",
    r"\\to": "approaches",
    r"\\pm": "plus or minus",
}


def verbalize_math_text(text: str) -> str:
    """Convert raw equations, Greek letters, and LaTeX markup into natural spoken academic prose."""
    out = (text or "").strip()
    if not out:
        return ""

    out = re.sub(r"\$\$([^$]+)\$\$", r" \1 ", out)
    out = re.sub(r"\$([^$]+)\$", r" \1 ", out)
    out = re.sub(r"\\\[(.+?)\\\]", r" \1 ", out)
    out = re.sub(r"\\\((.+?)\\\)", r" \1 ", out)

    out = re.sub(r"\\frac\s*\{([^{}]+)\}\s*\{([^{}]+)\}", r"\1 divided by \2", out)
    out = re.sub(r"\\sqrt\s*\{([^{}]+)\}", r"square root of \1", out)

    for pattern, spoken in _LATEX_COMMAND_MAP.items():
        out = re.sub(pattern + r"\b", f" {spoken} ", out)

    for sym, spoken in _GREEK_SPOKEN.items():
        out = out.replace(sym, f" {spoken} ")

    out = re.sub(r"\^2\b", " squared", out)
    out = re.sub(r"\^3\b", " cubed", out)
    out = re.sub(r"\^\{([^{}]+)\}", r" to the power of \1", out)
    out = re.sub(r"_\{([^{}]+)\}", r" sub \1", out)
    out = re.sub(r"([A-Za-z])_([A-Za-z0-9]+)\b", r"\1 sub \2", out)

    out = (
        out.replace("≥", " greater than or equal to ")
        .replace("≤", " less than or equal to ")
        .replace("≠", " not equal to ")
        .replace("≈", " approximately equal to ")
        .replace("±", " plus or minus ")
        .replace("×", " times ")
        .replace("÷", " divided by ")
        .replace("→", " leads to ")
        .replace("←", " comes from ")
        .replace("=", " equals ")
        .replace("%", " percent")
    )
    out = re.sub(r"\be\.g\.,?", "for example,", out, flags=re.IGNORECASE)
    out = re.sub(r"\bi\.e\.,?", "that is,", out, flags=re.IGNORECASE)
    out = re.sub(r"\bFigs?\.\s*", "Figure ", out)
    out = re.sub(r"\bEqs?\.\s*", "Equation ", out)
    out = re.sub(r"\bvs\.?", "versus", out, flags=re.IGNORECASE)
    out = re.sub(r"\\[a-zA-Z]+", " ", out)
    out = out.replace("{", " ").replace("}", " ")
    out = re.sub(r"\s+", " ", out).strip()
    return out


def split_natural_sentences(text: str) -> list[str]:
    """Split text into clean spoken chunks without breaking short phrases."""
    clean = re.sub(r"\s+", " ", (text or "").strip())
    if not clean:
        return []
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9(\"'\[])", clean)
    merged: list[str] = []
    for p in parts:
        p = p.strip()
        if not p:
            continue
        if merged and len(merged[-1]) < 24:
            merged[-1] = f"{merged[-1]} {p}"
        else:
            merged.append(p)
    return merged


def _default_pose_for_index(idx: int, total: int, slide: TeachingSlide, target_id: Optional[str]) -> AvatarPose:
    if idx == 0 and slide.slide_number == 1:
        return "welcome"
    if slide.layout_type == "summary" and idx == total - 1:
        return "appreciate"
    if target_id and any(k in target_id for k in ("eq", "chart", "table", "diagram", "visual")):
        return "point"
    if idx % 3 == 1:
        return "explain"
    if idx % 3 == 2:
        return "emphasize"
    return "speak"


def _pose_to_gesture(pose: AvatarPose) -> str:
    if pose == "point":
        return "point"
    if pose in ("welcome", "explain"):
        return "open"
    if pose in ("listen", "think", "wait"):
        return "listen"
    if pose == "appreciate":
        return "appreciate"
    return "teach"


def _narration_cache_key(slide: TeachingSlide, speed: float) -> str:
    raw = f"{slide.slide_id}|{round(speed, 2)}|{slide.teacher_narration}|{slide.speaker_notes}|{len(slide.narration_segments)}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


class _BoundedNarrationCache:
    """Thread-safe LRU cache avoiding redundant math-verbalization and segmentation work."""

    def __init__(self, max_entries: int = 256) -> None:
        self._lock = Lock()
        self._max = max_entries
        self._items: OrderedDict[str, PreparedSlideNarration] = OrderedDict()

    def get(self, key: str) -> Optional[PreparedSlideNarration]:
        with self._lock:
            item = self._items.get(key)
            if item is None:
                return None
            self._items.move_to_end(key)
            return item.model_copy(deep=True)

    def put(self, key: str, value: PreparedSlideNarration) -> None:
        with self._lock:
            self._items[key] = value.model_copy(deep=True)
            self._items.move_to_end(key)
            while len(self._items) > self._max:
                self._items.popitem(last=False)

    def size(self) -> int:
        with self._lock:
            return len(self._items)


narration_cache = _BoundedNarrationCache()


def prepare_slide_narration(slide: TeachingSlide, speed: float = 1.0) -> PreparedSlideNarration:
    """Build synchronized spoken segments with pointer targets and Prof. Anna poses (cached)."""
    speed = max(0.5, min(2.0, float(speed or 1.0)))
    ckey = _narration_cache_key(slide, speed)
    cached = narration_cache.get(ckey)
    if cached is not None:
        return cached
    raw_full = (slide.teacher_narration or slide.speaker_notes or "").strip()
    if not raw_full:
        bits = [slide.title]
        bits.extend(slide.visible_bullets[:4])
        if slide.practical_example:
            bits.append(slide.practical_example)
        if slide.understanding_question:
            bits.append(slide.understanding_question)
        raw_full = ". ".join(x.rstrip(".") for x in bits if x) + "."

    has_explicit_segments = bool(slide.narration_segments)
    if has_explicit_segments:
        raw_segments = [seg.spoken_text.strip() for seg in slide.narration_segments if seg.spoken_text.strip()]
    else:
        raw_segments = split_natural_sentences(raw_full) or [raw_full]

    fallback_targets: list[str] = ["slide-title"]
    for i in range(len(slide.visible_bullets)):
        fallback_targets.append(f"bullet-{i}")
    for ve in slide.visual_elements:
        if ve.element_id not in fallback_targets:
            fallback_targets.append(ve.element_id)
    if slide.practical_example:
        fallback_targets.append("example-box")

    pointer_by_id = {pt.target_element_id: pt for pt in slide.pointer_targets if pt.target_element_id}
    visual_by_id = {ve.element_id: ve for ve in slide.visual_elements}

    prepared: list[PreparedSegment] = []
    total = len(raw_segments)
    for idx, raw_text in enumerate(raw_segments):
        seg_obj = slide.narration_segments[idx] if (has_explicit_segments and idx < len(slide.narration_segments)) else None
        seg_id = seg_obj.segment_id if seg_obj else f"{slide.slide_id}_seg_{idx + 1}"
        spoken = verbalize_math_text(raw_text)
        word_count = max(1, len(spoken.split()))
        dur_ms = int(max(1400, (word_count / 2.45) * 1000 / speed))

        linked_action = slide.teaching_actions[idx] if idx < len(slide.teaching_actions) else None
        if seg_obj is not None:
            target_id = seg_obj.target_element_id
        elif linked_action is not None:
            target_id = linked_action.target_element_id
        else:
            from .lesson_planner import _match_semantic_target
            target_id, _ = _match_semantic_target(raw_text, slide.visual_elements, slide.pointer_targets)
        pt = pointer_by_id.get(target_id) if target_id else None
        ve = visual_by_id.get(target_id) if target_id else None
        bbox = (seg_obj.bbox if seg_obj else None) or (pt.bbox if pt else None) or (ve.bbox if ve else None)

        pose: AvatarPose = (
            seg_obj.pose
            if seg_obj and seg_obj.pose
            else (
                linked_action.pose
                if linked_action and linked_action.pose
                else _default_pose_for_index(idx, total, slide, target_id)
            )
        )
        action_type = linked_action.action_type if linked_action else ("point" if pose == "point" else "speak")
        pause_ms = seg_obj.pause_ms if seg_obj else (linked_action.pause_ms if linked_action else 250)
        b_note = (seg_obj.board_note if seg_obj and seg_obj.board_note else "") or ""
        b_action = (seg_obj.board_action if seg_obj and seg_obj.board_action else "write_note")
        p_surf = (seg_obj.pointer_surface if seg_obj and seg_obj.pointer_surface else ("board" if target_id else "none"))
        if not target_id and bbox is None and not b_note:
            p_surf = "none"

        prepared.append(
            PreparedSegment(
                segment_id=seg_id,
                segment_index=idx,
                raw_text=raw_text,
                spoken_text=spoken,
                board_note=b_note,
                board_action=b_action,
                pointer_surface=p_surf,
                estimated_duration_ms=dur_ms,
                pause_ms=pause_ms,
                target_element_id=target_id,
                bbox=bbox,
                action_type=action_type,
                pose=pose,
                gesture=_pose_to_gesture(pose),
            )
        )

    result = PreparedSlideNarration(
        slide_id=slide.slide_id,
        slide_number=slide.slide_number,
        title=slide.title,
        spoken_full_text=verbalize_math_text(raw_full),
        segments=prepared,
    )
    narration_cache.put(ckey, result)
    return result


def prepare_lesson_narration(
    lesson: LessonPlan,
    slide_id: Optional[str] = None,
    speed: float = 1.0,
) -> list[PreparedSlideNarration]:
    slides = [s for s in lesson.slides if (slide_id is None or s.slide_id == slide_id)]
    return [prepare_slide_narration(s, speed=speed) for s in slides]


def get_server_tts_capabilities() -> dict:
    """Report real server vs browser TTS capabilities honestly."""
    edge_ok = importlib.util.find_spec("edge_tts") is not None
    kokoro_py = importlib.util.find_spec("kokoro_onnx") is not None or importlib.util.find_spec("kokoro") is not None
    return {
        "server_neural_tts_available": bool(edge_ok or kokoro_py),
        "server_engine": "edge_tts_neural" if edge_ok else ("kokoro" if kokoro_py else "none"),
        "default_voice": "en-IN-PrabhatNeural" if edge_ok else "",
        "available_studio_voices": [
            {"id": v, "accent": k[0], "gender": k[1]}
            for k, v in STUDIO_NEURAL_VOICES.items()
        ] if edge_ok else [],
        "browser_engines": ["web_speech_synthesis", "kokoro_82m_wasm"],
        "recommended_client_engine": "edge_tts_neural" if edge_ok else "web_speech_synthesis",
        "narration_cache_entries": narration_cache.size(),
        "audio_preparation_note": (
            "Studio Neural Indian English (en-IN-PrabhatNeural / en-IN-NeerjaExpressiveNeural) is served via /api/tts "
            "using edge-tts with LRU MP3 caching (internet required). Falls back automatically to local browser voice offline."
            if edge_ok
            else "Server neural TTS package not installed; using browser Web Speech synthesis fallback."
        ),
    }


class PlaybackStateStore:
    """Thread-safe in-memory playback position & Q&A interruption store."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._states: dict[str, PlaybackCheckpoint] = {}

    def _key(self, session_id: str, lesson_id: str) -> str:
        return f"{session_id}::{lesson_id}"

    def get(self, session_id: str, lesson_id: str) -> PlaybackCheckpoint:
        with self._lock:
            key = self._key(session_id, lesson_id)
            if key not in self._states:
                self._states[key] = PlaybackCheckpoint(session_id=session_id, lesson_id=lesson_id)
            return self._states[key].model_copy(deep=True)

    def save(self, checkpoint: PlaybackCheckpoint) -> PlaybackCheckpoint:
        with self._lock:
            key = self._key(checkpoint.session_id, checkpoint.lesson_id)
            stored = checkpoint.model_copy(deep=True)
            self._states[key] = stored
            return stored.model_copy(deep=True)

    def interrupt_for_question(
        self,
        session_id: str,
        lesson_id: str,
        slide_index: int,
        segment_index: int,
        question: str,
    ) -> PlaybackCheckpoint:
        with self._lock:
            key = self._key(session_id, lesson_id)
            cur = self._states.get(key) or PlaybackCheckpoint(session_id=session_id, lesson_id=lesson_id)
            cur.interrupted_slide_index = slide_index
            cur.interrupted_segment_index = segment_index
            cur.slide_index = slide_index
            cur.segment_index = segment_index
            cur.last_question = question
            cur.status = PlaybackStatus.ANSWERING
            self._states[key] = cur
            return cur.model_copy(deep=True)

    def resume_from_interruption(self, session_id: str, lesson_id: str) -> PlaybackCheckpoint:
        with self._lock:
            key = self._key(session_id, lesson_id)
            cur = self._states.get(key) or PlaybackCheckpoint(session_id=session_id, lesson_id=lesson_id)
            if cur.interrupted_slide_index is not None:
                cur.slide_index = cur.interrupted_slide_index
            if cur.interrupted_segment_index is not None:
                cur.segment_index = cur.interrupted_segment_index
            cur.interrupted_slide_index = None
            cur.interrupted_segment_index = None
            cur.status = PlaybackStatus.SPEAKING
            self._states[key] = cur
            return cur.model_copy(deep=True)


playback_store = PlaybackStateStore()
