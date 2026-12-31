"""Session-isolated lesson cache with optional local-disk JSON persistence and async background job manager."""

import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import threading
import uuid
from typing import Any, Callable, Coroutine

from ..config import PROJECT_ROOT, settings
from ..schemas.lessons import JobStatusResponse, LessonPlan


LECTURES_DIR = PROJECT_ROOT / "data" / "lectures"


def _safe_id(raw: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "", str(raw or ""))[:64]


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def summarize_lesson(lesson: LessonPlan) -> dict[str, Any]:
    return {
        "lesson_id": lesson.lesson_id,
        "schema_version": lesson.schema_version,
        "session_id": lesson.session_id,
        "lesson_title": lesson.lesson_title,
        "source_doc_id": lesson.source_doc_id,
        "source_filename": lesson.source_filename,
        "source_file_type": lesson.source_file_type,
        "source_checksum": lesson.source_checksum,
        "workflow": lesson.workflow,
        "generation_mode": lesson.generation_mode,
        "slide_count": len(lesson.slides),
        "audience_level": lesson.audience_level,
        "teaching_style": lesson.teaching_style,
        "theme": lesson.theme,
        "custom_instructions": lesson.custom_instructions,
        "estimated_duration_minutes": lesson.estimated_duration_minutes,
        "estimated_duration_seconds": lesson.estimated_duration_seconds,
        "provider_used": lesson.provider_used,
        "created_at": lesson.created_at,
        "updated_at": lesson.updated_at,
    }


class LessonStore:
    def __init__(self, persist_dir: Path | None = None) -> None:
        self._lock = threading.Lock()
        self._lessons: dict[str, dict[str, LessonPlan]] = {}
        self._by_id: dict[str, LessonPlan] = {}
        self._persist_dir = persist_dir if persist_dir is not None else LECTURES_DIR
        self._load_persisted()

    def _can_persist(self) -> bool:
        return not settings.is_cloud_hosted

    def _path_for(self, lesson_id: str) -> Path:
        safe = _safe_id(lesson_id)
        if not safe:
            raise ValueError("Invalid lesson identifier.")
        return self._persist_dir / f"{safe}.json"

    def _load_persisted(self) -> None:
        if not self._can_persist() or not self._persist_dir.exists():
            return
        for fp in self._persist_dir.glob("*.json"):
            try:
                raw = json.loads(fp.read_text(encoding="utf-8"))
                lesson = LessonPlan.model_validate(raw)
                self._lessons.setdefault(lesson.session_id, {})[lesson.lesson_id] = lesson
                self._by_id[lesson.lesson_id] = lesson
            except Exception:
                # Skip corrupt files safely without breaking startup
                continue

    def _write_disk(self, lesson: LessonPlan) -> None:
        if not self._can_persist():
            return
        try:
            self._persist_dir.mkdir(parents=True, exist_ok=True)
            data = lesson.model_dump(mode="json")
            # Defensive guard: never store secrets/keys in persisted lecture JSON
            for bad_key in ("api_key", "token", "secret", "password"):
                data.pop(bad_key, None)
            self._path_for(lesson.lesson_id).write_text(
                json.dumps(data, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception:
            pass

    def save(self, lesson: LessonPlan) -> None:
        now = _now_iso()
        if not lesson.created_at:
            lesson.created_at = now
        lesson.updated_at = now
        with self._lock:
            self._lessons.setdefault(lesson.session_id, {})[lesson.lesson_id] = lesson
            self._by_id[lesson.lesson_id] = lesson
            self._write_disk(lesson)

    def get(self, session_id: str, lesson_id: str) -> LessonPlan | None:
        with self._lock:
            found = self._lessons.get(session_id, {}).get(lesson_id)
            if found:
                return found
            return None

    def get_by_id(self, lesson_id: str) -> LessonPlan | None:
        safe = _safe_id(lesson_id)
        with self._lock:
            return self._by_id.get(safe)

    def list_for_session(self, session_id: str) -> list[LessonPlan]:
        with self._lock:
            return list(self._lessons.get(session_id, {}).values())

    def list_all(self, session_id: str | None = None) -> list[LessonPlan]:
        with self._lock:
            items = (
                list(self._lessons.get(session_id, {}).values())
                if session_id
                else list(self._by_id.values())
            )
        items.sort(key=lambda l: l.updated_at or l.created_at or "", reverse=True)
        return items

    def update_metadata(
        self,
        lesson_id: str,
        title: str | None = None,
        custom_instructions: str | None = None,
    ) -> LessonPlan | None:
        safe = _safe_id(lesson_id)
        with self._lock:
            lesson = self._by_id.get(safe)
            if not lesson:
                return None
            if title is not None and title.strip():
                lesson.lesson_title = title.strip()[:160]
            if custom_instructions is not None:
                lesson.custom_instructions = custom_instructions.strip()[:2000]
            lesson.updated_at = _now_iso()
            self._write_disk(lesson)
            return lesson

    def delete(self, lesson_id: str) -> bool:
        safe = _safe_id(lesson_id)
        with self._lock:
            lesson = self._by_id.pop(safe, None)
            if lesson:
                bucket = self._lessons.get(lesson.session_id)
                if bucket:
                    bucket.pop(safe, None)
            if self._can_persist():
                try:
                    fp = self._path_for(safe)
                    if fp.exists():
                        fp.unlink()
                except Exception:
                    pass
            return lesson is not None

    def persistence_mode(self) -> str:
        return "local_disk_json" if self._can_persist() else "session_memory"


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
                rec.message = f"Prepared {len(lesson.slides)} teaching slides."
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
