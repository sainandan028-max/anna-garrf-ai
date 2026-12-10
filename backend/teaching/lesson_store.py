"""Session-isolated content-addressed lesson cache, slide variants, and measurable job progress."""

from __future__ import annotations

import asyncio
import hashlib
import json
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Coroutine, Optional

from ..schemas.lessons import JobStatusResponse, LessonPlan


class LessonStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._lessons: dict[str, dict[str, LessonPlan]] = {}
        self._signature_index: dict[str, dict[str, str]] = {}  # session_id -> {signature -> lesson_id}
        self._variant_cache: dict[str, dict[str, dict[str, Any]]] = {}  # session_id -> {key -> payload}

    @staticmethod
    def compute_signature(parts: dict[str, Any]) -> str:
        # Never accept secrets/api_key inside signature payload
        safe = {k: v for k, v in parts.items() if "key" not in k.lower() and "token" not in k.lower()}
        raw = json.dumps(safe, sort_keys=True, default=str)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]

    def save(self, lesson: LessonPlan, signature: str = "") -> None:
        with self._lock:
            self._lessons.setdefault(lesson.session_id, {})[lesson.lesson_id] = lesson
            if signature:
                self._signature_index.setdefault(lesson.session_id, {})[signature] = lesson.lesson_id

    def get(self, session_id: str, lesson_id: str) -> LessonPlan | None:
        with self._lock:
            return self._lessons.get(session_id, {}).get(lesson_id)

    def get_by_signature(self, session_id: str, signature: str) -> LessonPlan | None:
        with self._lock:
            lid = self._signature_index.get(session_id, {}).get(signature)
            if not lid:
                return None
            plan = self._lessons.get(session_id, {}).get(lid)
            if not plan:
                return None
            copy = plan.model_copy(deep=True)
            copy.cache_hit = True
            return copy

    def save_slide_variant(self, session_id: str, lesson_id: str, slide_id: str, variant: str, payload: dict[str, Any]) -> None:
        with self._lock:
            key = f"{lesson_id}::{slide_id}::{variant}"
            self._variant_cache.setdefault(session_id, {})[key] = dict(payload)

    def get_slide_variant(self, session_id: str, lesson_id: str, slide_id: str, variant: str) -> dict[str, Any] | None:
        with self._lock:
            key = f"{lesson_id}::{slide_id}::{variant}"
            hit = self._variant_cache.get(session_id, {}).get(key)
            return dict(hit) if hit else None

    def list_for_session(self, session_id: str) -> list[LessonPlan]:
        with self._lock:
            return list(self._lessons.get(session_id, {}).values())


@dataclass
class JobRecord:
    job_id: str
    status: str = "queued"
    progress: int = 0
    stage: str = "queued"
    message: str = ""
    completed_slides: int = 0
    total_slides: int = 0
    completed_segments: int = 0
    total_segments: int = 0
    started_at: float = field(default_factory=time.monotonic)
    eta_seconds: Optional[float] = None
    can_resume: bool = False
    lesson_id: str | None = None
    error: str | None = None
    task: asyncio.Task[Any] | None = None

    def update_slide_progress(self, completed: int, total: int, stage: str, message: str, segments_done: int = 0, segments_total: int = 0) -> None:
        self.stage = stage
        self.message = message
        self.completed_slides = completed
        self.total_slides = total
        self.completed_segments = segments_done
        self.total_segments = segments_total
        elapsed = max(0.01, time.monotonic() - self.started_at)
        if total > 0:
            self.progress = min(96, max(10, int(15 + (80 * completed / total))))
        if completed >= 1 and total > completed:
            per_slide = elapsed / completed
            self.eta_seconds = round(per_slide * (total - completed), 1)
        elif completed >= total and total > 0:
            self.eta_seconds = 0.0
        else:
            self.eta_seconds = None


class JobManager:
    def __init__(self) -> None:
        self._jobs: dict[str, JobRecord] = {}

    def create(self) -> JobRecord:
        jid = "job-" + uuid.uuid4().hex[:10]
        rec = JobRecord(job_id=jid)
        self._jobs[jid] = rec
        return rec

    def get_status(self, job_id: str) -> JobStatusResponse | None:
        rec = self._jobs.get(job_id)
        if not rec:
            return None
        return JobStatusResponse(
            job_id=rec.job_id,
            status=rec.status,  # type: ignore[arg-type]
            progress=rec.progress,
            stage=rec.stage,
            message=rec.message,
            completed_slides=rec.completed_slides,
            total_slides=rec.total_slides,
            completed_segments=rec.completed_segments,
            total_segments=rec.total_segments,
            elapsed_seconds=round(max(0.0, time.monotonic() - rec.started_at), 1),
            eta_seconds=rec.eta_seconds,
            can_resume=rec.can_resume,
            lesson_id=rec.lesson_id,
            error=rec.error,
        )

    def cancel(self, job_id: str) -> bool:
        rec = self._jobs.get(job_id)
        if not rec:
            return False
        if rec.task and not rec.task.done():
            rec.task.cancel()
        rec.status = "cancelled"
        rec.stage = "cancelled"
        rec.can_resume = rec.completed_slides > 0
        rec.message = "Job cancelled by user."
        return True

    def launch(
        self,
        coro_factory: Callable[[JobRecord], Coroutine[Any, Any, LessonPlan]],
    ) -> JobRecord:
        rec = self.create()

        async def _runner() -> None:
            rec.status = "running"
            rec.started_at = time.monotonic()
            try:
                lesson = await coro_factory(rec)
                rec.lesson_id = lesson.lesson_id
                rec.completed_slides = len(lesson.slides)
                rec.total_slides = len(lesson.slides)
                tot_segs = sum(len(s.narration_segments) for s in lesson.slides)
                rec.completed_segments = tot_segs
                rec.total_segments = tot_segs
                rec.progress = 100
                rec.eta_seconds = 0.0
                rec.stage = "ready"
                rec.status = "completed"
                rec.message = f"Ready to teach: {len(lesson.slides)} slides ({tot_segs} narration segments)."
            except asyncio.CancelledError:
                rec.status = "cancelled"
                rec.stage = "cancelled"
                rec.can_resume = rec.completed_slides > 0
                rec.message = "Generation cancelled."
            except Exception as exc:
                rec.status = "failed"
                rec.stage = "error"
                rec.error = str(exc)
                rec.can_resume = rec.completed_slides > 0
                rec.message = f"Failed: {exc}"

        rec.task = asyncio.create_task(_runner())
        return rec


lesson_store = LessonStore()
job_manager = JobManager()
