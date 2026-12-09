"""Session-isolated lesson cache and async background job manager."""

import asyncio
import threading
import uuid
from dataclasses import dataclass, field
from typing import Callable, Coroutine, Any

from ..schemas.lessons import JobStatusResponse, LessonPlan


class LessonStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._lessons: dict[str, dict[str, LessonPlan]] = {}

    def save(self, lesson: LessonPlan) -> None:
        with self._lock:
            self._lessons.setdefault(lesson.session_id, {})[lesson.lesson_id] = lesson

    def get(self, session_id: str, lesson_id: str) -> LessonPlan | None:
        with self._lock:
            return self._lessons.get(session_id, {}).get(lesson_id)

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
    lesson_id: str | None = None
    error: str | None = None
    task: asyncio.Task[Any] | None = None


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
        rec.message = "Job cancelled by user."
        return True

    def launch(
        self,
        coro_factory: Callable[[JobRecord], Coroutine[Any, Any, LessonPlan]],
    ) -> JobRecord:
        rec = self.create()

        async def _runner() -> None:
            rec.status = "running"
            try:
                lesson = await coro_factory(rec)
                rec.lesson_id = lesson.lesson_id
                rec.progress = 100
                rec.stage = "completed"
                rec.status = "completed"
                rec.message = f"Generated {len(lesson.slides)} teaching slides."
            except asyncio.CancelledError:
                rec.status = "cancelled"
                rec.stage = "cancelled"
                rec.message = "Generation cancelled."
            except Exception as exc:
                rec.status = "failed"
                rec.stage = "error"
                rec.error = str(exc)
                rec.message = f"Failed: {exc}"

        rec.task = asyncio.create_task(_runner())
        return rec


lesson_store = LessonStore()
job_manager = JobManager()
