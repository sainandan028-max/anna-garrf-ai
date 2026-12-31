"""Session-isolated content-addressed lesson cache, slide variants, and measurable job progress."""

from __future__ import annotations

import asyncio
import hashlib
import json
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
import re
from typing import Any, Callable, Coroutine, Optional

from ..config import NEXTGEN_DIR, settings
from ..schemas.lessons import JobStatusResponse, LessonPlan


LECTURES_DIR = NEXTGEN_DIR / "data" / "lectures"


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
        "source_checksum": lesson.doc_checksum,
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
        self._signature_index: dict[str, dict[str, str]] = {}  # session_id -> {signature -> lesson_id}
        self._variant_cache: dict[str, dict[str, dict[str, Any]]] = {}  # session_id -> {key -> payload}
        self._persist_dir = persist_dir if persist_dir is not None else LECTURES_DIR
        self._load_persisted()

    def _can_persist(self) -> bool:
        return not settings.is_cloud_hosted

    def _path_for(self, lesson_id: str) -> Path:
        safe = _safe_id(lesson_id)
        if not safe:
            raise ValueError("Invalid lesson identifier.")
        return self._persist_dir / f"{safe}.json"

    def _sig_path(self) -> Path:
        return self._persist_dir / "_signatures.json"

    def _load_persisted(self) -> None:
        if not self._can_persist() or not self._persist_dir.exists():
            return
        for fp in self._persist_dir.glob("*.json"):
            if fp.name.startswith("_"):
                continue
            try:
                raw = json.loads(fp.read_text(encoding="utf-8"))
                lesson = LessonPlan.model_validate(raw)
                self._lessons.setdefault(lesson.session_id, {})[lesson.lesson_id] = lesson
                self._by_id[lesson.lesson_id] = lesson
            except Exception:
                continue
        sig_fp = self._sig_path()
        if sig_fp.exists():
            try:
                raw_sigs = json.loads(sig_fp.read_text(encoding="utf-8"))
                if isinstance(raw_sigs, dict):
                    for sid, mapping in raw_sigs.items():
                        if isinstance(mapping, dict):
                            valid = {k: v for k, v in mapping.items() if v in self._by_id}
                            if valid:
                                self._signature_index[str(sid)] = valid
            except Exception:
                pass

    def _write_signatures(self) -> None:
        if not self._can_persist():
            return
        try:
            self._persist_dir.mkdir(parents=True, exist_ok=True)
            self._sig_path().write_text(
                json.dumps(self._signature_index, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception:
            pass

    def _write_disk(self, lesson: LessonPlan) -> None:
        if not self._can_persist():
            return
        try:
            self._persist_dir.mkdir(parents=True, exist_ok=True)
            data = lesson.model_dump(mode="json")
            for bad_key in ("api_key", "token", "secret", "password"):
                data.pop(bad_key, None)
            self._path_for(lesson.lesson_id).write_text(
                json.dumps(data, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception:
            pass

    @staticmethod
    def compute_signature(parts: dict[str, Any]) -> str:
        # Never accept secrets/api_key inside signature payload
        safe = {k: v for k, v in parts.items() if "key" not in k.lower() and "token" not in k.lower()}
        raw = json.dumps(safe, sort_keys=True, default=str)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]

    def save(self, lesson: LessonPlan, signature: str = "") -> None:
        now = _now_iso()
        if not lesson.created_at:
            lesson.created_at = now
        lesson.updated_at = now
        with self._lock:
            self._lessons.setdefault(lesson.session_id, {})[lesson.lesson_id] = lesson
            self._by_id[lesson.lesson_id] = lesson
            if signature:
                self._signature_index.setdefault(lesson.session_id, {})[signature] = lesson.lesson_id
                self._write_signatures()
            self._write_disk(lesson)

    def get(self, session_id: str, lesson_id: str) -> LessonPlan | None:
        with self._lock:
            return self._lessons.get(session_id, {}).get(lesson_id)

    def get_by_id(self, lesson_id: str) -> LessonPlan | None:
        safe = _safe_id(lesson_id)
        with self._lock:
            return self._by_id.get(safe)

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
            sig_changed = False
            for sid in list(self._signature_index.keys()):
                smap = self._signature_index[sid]
                stale = [k for k, v in smap.items() if v == safe]
                for k in stale:
                    del smap[k]
                    sig_changed = True
                if not smap:
                    del self._signature_index[sid]
            if sig_changed:
                self._write_signatures()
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
