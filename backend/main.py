"""FastAPI backend serving the two-mode AI provider layer, Document Intelligence & RAG, and preserved Prof. GARRF-Anna classroom UI."""

import asyncio
from collections import defaultdict, deque
import importlib.util
import time
import uuid
from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .config import ASSETS_DIR, FRONTEND_DIR, MODEL_PROFILES, NANDU_DIR, settings
from .documents.extractor import DocumentExtractionError, MAX_UPLOAD_BYTES, extract_document, extract_document_with_assets
from .documents.session_store import document_store
from .local_ai.benchmark import run_lightweight_benchmark
from .local_ai.model_config import GARRF_ANNA_9B_PROFILE, OptimizationPreference
from .local_ai.model_manager import LocalModelNotReadyError, model_manager
from .local_ai.recommender import recommend_models
from .presentations.pptx_exporter import export_lesson_to_pptx
from .presentations.themes import THEMES
from .presentations.validator import LayoutValidationReport, validate_deck_layout
from .providers.base import ProviderError, cancellation_registry
from .providers.registry import create_provider
from .retrieval.chunker import chunk_document
from .retrieval.rag import answer_question_with_rag
from .schemas.ai import (
    ChatRequest,
    ChatResponse,
    ExecutionMode,
    HealthResponse,
    ProviderConnectionConfig,
    ProviderTestResponse,
    ProviderType,
)
from .schemas.documents import DocumentIR, QARequest, QAResponse, UploadResponse
from .schemas.lessons import (
    ExplainSlideVariantRequest,
    ExplainSlideVariantResponse,
    JobStatusResponse,
    LessonGenerateRequest,
    LessonPlan,
    RegenerateSlideRequest,
    TeachingSlide,
)
from .teaching.lesson_planner import explain_slide_variant, generate_lesson_plan, regenerate_single_slide
from .teaching.lesson_store import job_manager, lesson_store, summarize_lesson
from .teaching.playback import (
    PlaybackCheckpoint,
    PrepareNarrationRequest,
    PreparedSlideNarration,
    TTSPrepareRequest,
    get_server_tts_capabilities,
    playback_store,
    prepare_lesson_narration,
    split_natural_sentences,
    synthesize_studio_neural_mp3,
    verbalize_math_text,
)


app = FastAPI(
    title="Anna GARRF AI — Intelligent Classroom Backend",
    version="0.6.0-milestone6",
    description="Preserved Anna GARRF AI Classroom + Two-Mode AI (Anna GARRF 9B / Online API) + Document Intelligence, PPTX Generation, Voice Teaching & Live Pointer",
)

_rate_buckets: dict[str, deque[float]] = defaultdict(deque)


@app.middleware("http")
async def security_and_rate_limit_middleware(request: Request, call_next):
    path = request.url.path
    # Enforce optional staging/hosted Bearer token or local connector token on /api/*
    expected_token = settings.backend_access_token.strip()
    local_token = settings.local_connector_token.strip()
    if (
        expected_token
        and path.startswith("/api/")
        and path not in ("/api/health", "/api/deployment-info")
        and request.method != "OPTIONS"
    ):
        auth = request.headers.get("Authorization", "")
        if auth != f"Bearer {expected_token}":
            return JSONResponse(status_code=401, content={"detail": "Valid backend access token required."})
    if (
        local_token
        and not settings.is_cloud_hosted
        and path.startswith("/api/garrf-anna/")
        and request.method != "OPTIONS"
    ):
        conn_tok = request.headers.get("X-Anna-Connector-Token", "") or request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
        if conn_tok != local_token:
            return JSONResponse(status_code=401, content={"detail": "Valid X-Anna-Connector-Token required for local connector."})

    # Per-IP sliding-window rate limit for /api/* routes
    if path.startswith("/api/") and request.method != "OPTIONS" and settings.rate_limit_rpm > 0:
        client_ip = (request.headers.get("CF-Connecting-IP") or (request.client.host if request.client else "local")).split(",")[0].strip()
        now = time.monotonic()
        bucket = _rate_buckets[client_ip]
        cutoff = now - 60.0
        while bucket and bucket[0] < cutoff:
            bucket.popleft()
        if len(bucket) >= settings.rate_limit_rpm:
            return JSONResponse(status_code=429, content={"detail": "Too many requests. Please slow down and retry shortly."})
        bucket.append(now)

    response = await call_next(request)
    if request.headers.get("Access-Control-Request-Private-Network", "").lower() == "true":
        response.headers.setdefault("Access-Control-Allow-Private-Network", "true")
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    return response


app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_allow_origins_list,
    allow_origin_regex=r"^https://[a-zA-Z0-9-]+\.onrender\.com$",
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization", "X-Anna-Connector-Token"],
)


@app.middleware("http")
async def private_network_preflight_middleware(request: Request, call_next):
    # Ensure Chrome/Edge Private Network Access preflights from https://*.onrender.com -> http://127.0.0.1:8000 succeed
    response = await call_next(request)
    if request.headers.get("Access-Control-Request-Private-Network", "").lower() == "true":
        response.headers["Access-Control-Allow-Private-Network"] = "true"
    return response


@app.exception_handler(ProviderError)
async def provider_error_handler(_, exc: ProviderError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.message, "code": exc.code})


@app.exception_handler(DocumentExtractionError)
async def doc_error_handler(_, exc: DocumentExtractionError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.message, "code": "document_error"})


@app.get("/api/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    return HealthResponse(
        status="ok",
        service="anna-garrf-ai",
        milestone="6",
        local_profile=GARRF_ANNA_9B_PROFILE.model_profile_name,
    )


@app.get("/api/deployment-info")
async def deployment_info() -> dict:
    """Report real runtime hosting profile, upload limits, and local inference capability."""
    return {
        "deployment_profile": "cloud_hosted" if settings.is_cloud_hosted else "local_offline",
        "cloud_hosted": settings.is_cloud_hosted,
        "garrf_anna_local_supported": not settings.is_cloud_hosted,
        "max_upload_mb": MAX_UPLOAD_BYTES // (1024 * 1024),
        "auth_required": bool(settings.backend_access_token.strip()),
    }


@app.get("/api/profiles")
async def get_model_profiles() -> dict:
    return {
        "local_profile": GARRF_ANNA_9B_PROFILE.model_dump(),
        "profiles": MODEL_PROFILES,
    }


class LocalSelectRequest(BaseModel):
    profile_id: str = "auto"
    preference: OptimizationPreference = "balanced"


class LocalBenchmarkRequest(BaseModel):
    profile_id: str = "auto"
    weights_path: str = ""


@app.get("/api/garrf-anna/status")
async def garrf_anna_status(
    weights_path: str = Query(default=""),
    profile_id: str = Query(default=""),
    preference: OptimizationPreference = Query(default="balanced"),
) -> dict:
    """Return hardware detection, adaptive Qwen3.5 recommendations, local readiness, and checks."""
    status = model_manager.status(weights_path=weights_path, profile_id=profile_id, preference=preference)
    status["python_pptx_available"] = importlib.util.find_spec("pptx") is not None
    status["pdfplumber_available"] = importlib.util.find_spec("pdfplumber") is not None
    status["python_docx_available"] = importlib.util.find_spec("docx") is not None
    status["anna_assets_available"] = (ASSETS_DIR / "anna.png").exists()
    status["institutional_server_configured"] = bool(settings.campus_base_url.strip())
    status["is_hosted_server"] = settings.is_cloud_hosted
    status["connector_auth_required"] = bool(settings.local_connector_token.strip())
    return status


@app.get("/api/garrf-anna/recommend")
async def garrf_anna_recommend(
    preference: OptimizationPreference = Query(default="balanced"),
    weights_path: str = Query(default=""),
) -> dict:
    status = model_manager.status(weights_path=weights_path, profile_id="auto", preference=preference)
    return {
        "hardware": {
            "os": status["os"],
            "cpu_model": status.get("cpu_model"),
            "cpu_physical_cores": status.get("cpu_physical_cores"),
            "cpu_logical_threads": status.get("cpu_logical_threads"),
            "system_ram_gb": status["system_ram_gb"],
            "available_ram_gb": status.get("available_ram_gb"),
            "gpu_name": status["gpu_name"],
            "gpu_is_integrated": status.get("gpu_is_integrated"),
            "vram_gb": status["vram_gb"],
            "available_vram_gb": status.get("available_vram_gb"),
            "device_label": status["device_label"],
        },
        "recommended_profile_id": status["recommended_profile_id"],
        "recommendation_summary": status["recommendation_summary"],
        "profiles": status["profiles"],
        "is_hosted_server": settings.is_cloud_hosted,
    }


@app.post("/api/garrf-anna/select")
async def select_local_profile(req: LocalSelectRequest) -> dict:
    return model_manager.set_selection(profile_id=req.profile_id, preference=req.preference)


@app.post("/api/garrf-anna/benchmark")
async def benchmark_local_profile(req: LocalBenchmarkRequest) -> dict:
    if settings.is_cloud_hosted:
        raise HTTPException(
            status_code=400,
            detail="Cannot benchmark local models on the hosted Render server; connect your local companion engine.",
        )
    try:
        return await asyncio.to_thread(run_lightweight_benchmark, model_manager, req.profile_id, req.weights_path)
    except LocalModelNotReadyError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.post("/api/garrf-anna/unload")
async def unload_local_model() -> dict:
    unloaded = model_manager.unload_model()
    return {"unloaded": unloaded}


@app.get("/api/models")
async def list_models(
    mode: ExecutionMode = Query(default="garrf_anna_ai"),
    provider: ProviderType = Query(default="huggingface_qwen35_9b"),
    base_url: str = Query(default=""),
) -> dict:
    if mode == "online_api":
        raise HTTPException(
            status_code=400,
            detail="Use POST /api/providers/test with explicit_online_consent=true to inspect online models securely.",
        )
    cfg = ProviderConnectionConfig(mode=mode, provider=provider, base_url=base_url)
    adapter = create_provider(cfg)
    models = await adapter.list_models()
    return {"mode": mode, "provider": provider, "models": [m.model_dump() for m in models]}


@app.post("/api/providers/test", response_model=ProviderTestResponse)
async def test_provider_connection(config: ProviderConnectionConfig) -> ProviderTestResponse:
    adapter = create_provider(config)
    return await adapter.check_connection()


@app.post("/api/chat", response_model=ChatResponse)
async def chat_inference(req: ChatRequest) -> ChatResponse:
    request_id = req.request_id or str(uuid.uuid4())
    adapter = create_provider(req.config)
    t0 = time.perf_counter()

    async def _run() -> tuple[str, dict | None, dict]:
        if req.structured_schema:
            data, usage = await adapter.generate_structured_output(
                req.messages, req.structured_schema, request_id=request_id
            )
            return "", data, usage
        text, usage = await adapter.generate_text(req.messages, request_id=request_id)
        return text, None, usage

    task = asyncio.create_task(_run())
    cancellation_registry.register(request_id, task)
    try:
        content, structured, usage = await task
    except asyncio.CancelledError as exc:
        raise ProviderError("Inference request was cancelled by the user.", status_code=499, code="cancelled") from exc
    finally:
        cancellation_registry.unregister(request_id)

    latency = round((time.perf_counter() - t0) * 1000, 1)
    return ChatResponse(
        request_id=request_id,
        mode=req.config.mode,
        provider=req.config.provider,
        model=req.config.model or GARRF_ANNA_9B_PROFILE.model_profile_name,
        content=content,
        structured_data=structured,
        capabilities=adapter.get_capabilities(),
        latency_ms=latency,
        usage=usage,
    )


@app.post("/api/chat/stream")
async def chat_stream(req: ChatRequest) -> StreamingResponse:
    request_id = req.request_id or str(uuid.uuid4())
    adapter = create_provider(req.config)

    async def event_stream():
        try:
            async for token in adapter.stream_response(req.messages, request_id=request_id):
                if cancellation_registry.is_cancelled(request_id):
                    yield "event: cancelled\ndata: cancelled\n\n"
                    return
                safe = token.replace("\n", "\\n")
                yield f"data: {safe}\n\n"
            yield "event: done\ndata: [DONE]\n\n"
        except ProviderError as exc:
            yield f"event: error\ndata: {exc.message}\n\n"
        finally:
            cancellation_registry.unregister(request_id)

    return StreamingResponse(event_stream(), media_type="text/event-stream")


@app.post("/api/requests/{request_id}/cancel")
async def cancel_inference(request_id: str) -> dict:
    cancelled = cancellation_registry.cancel(request_id)
    return {"request_id": request_id, "cancelled": cancelled}


# --- Milestone 2: Document Intelligence & Document-Grounded RAG Q&A ---

@app.post("/api/documents/upload", response_model=UploadResponse)
async def upload_document(
    file: UploadFile = File(...),
    session_id: str = Form(default="default"),
) -> UploadResponse:
    raw = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(raw) > MAX_UPLOAD_BYTES:
        raise DocumentExtractionError(
            f"Uploaded file exceeds maximum allowed size ({MAX_UPLOAD_BYTES // (1024 * 1024)} MB).",
            413,
        )
    doc_ir, visual_assets = extract_document_with_assets(raw, file.filename or "upload.pdf")
    chunks = chunk_document(doc_ir)
    document_store.add_document(session_id, doc_ir, chunks, visual_assets=visual_assets)
    return UploadResponse(session_id=session_id, document=doc_ir, chunk_count=len(chunks))


@app.get("/api/documents/{session_id}/{doc_id}/visual/{asset_id}")
async def get_document_visual_asset(session_id: str, doc_id: str, asset_id: str) -> Response:
    found = document_store.get_visual_asset(session_id, doc_id, asset_id)
    if not found:
        raise HTTPException(status_code=404, detail="Visual asset not found.")
    raw_bytes, media_type = found
    return Response(content=raw_bytes, media_type=media_type or "image/png")


@app.get("/api/documents/{session_id}")
async def list_session_documents(session_id: str) -> dict:
    docs = document_store.list_documents(session_id)
    return {
        "session_id": session_id,
        "documents": [
            {
                "doc_id": d.doc_id,
                "filename": d.filename,
                "file_type": d.file_type,
                "title": d.title,
                "total_pages": d.total_pages,
                "warnings": d.extraction_warnings,
            }
            for d in docs
        ],
    }


@app.get("/api/documents/{session_id}/{doc_id}", response_model=DocumentIR)
async def get_session_document(session_id: str, doc_id: str) -> DocumentIR:
    doc = document_store.get_document(session_id, doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found in this session.")
    return doc


@app.delete("/api/documents/{session_id}/{doc_id}")
async def delete_session_document(session_id: str, doc_id: str) -> dict:
    deleted = document_store.delete_document(session_id, doc_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Document not found in this session.")
    return {"deleted": True, "doc_id": doc_id}


@app.delete("/api/sessions/{session_id}")
async def delete_session(session_id: str) -> dict:
    return {"deleted": document_store.delete_session(session_id), "session_id": session_id}


@app.post("/api/qa/ask", response_model=QAResponse)
async def ask_document_qa(req: QARequest) -> QAResponse:
    chunks = document_store.get_chunks(req.session_id, doc_id=req.active_doc_id)
    return await answer_question_with_rag(req, chunks)


# --- Milestone 3: Intelligent Lesson Planning & Slide Generation ---

@app.post("/api/lessons/generate", response_model=LessonPlan)
async def create_lesson(req: LessonGenerateRequest) -> LessonPlan:
    doc = document_store.get_document(req.session_id, req.doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Uploaded document not found in session.")
    return await generate_lesson_plan(doc, req)


@app.post("/api/lessons/generate-async")
async def create_lesson_async(req: LessonGenerateRequest) -> dict:
    doc = document_store.get_document(req.session_id, req.doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Uploaded document not found in session.")
    rec = job_manager.launch(lambda job: generate_lesson_plan(doc, req, job=job))
    return {"job_id": rec.job_id, "status": rec.status}


@app.get("/api/jobs/{job_id}", response_model=JobStatusResponse)
async def get_job_status(job_id: str) -> JobStatusResponse:
    st = job_manager.get_status(job_id)
    if not st:
        raise HTTPException(status_code=404, detail="Job not found.")
    return st


@app.post("/api/jobs/{job_id}/cancel")
async def cancel_job(job_id: str) -> dict:
    return {"job_id": job_id, "cancelled": job_manager.cancel(job_id)}


@app.get("/api/lessons/{session_id}/{lesson_id}", response_model=LessonPlan)
async def get_lesson(session_id: str, lesson_id: str) -> LessonPlan:
    lesson = lesson_store.get(session_id, lesson_id) or lesson_store.get_by_id(lesson_id)
    if not lesson:
        raise HTTPException(status_code=404, detail="Lesson not found in session.")
    return lesson


# --- Persistent Lecture Library Endpoints ---

class UpdateLectureRequest(BaseModel):
    lesson_title: str | None = None
    custom_instructions: str | None = None


@app.get("/api/lectures")
async def list_lectures(session_id: str | None = Query(default=None)) -> dict:
    items = lesson_store.list_all(session_id=session_id)
    return {
        "persistence_mode": lesson_store.persistence_mode(),
        "lectures": [summarize_lesson(l) for l in items],
    }


@app.get("/api/lectures/{lesson_id}", response_model=LessonPlan)
async def get_lecture(lesson_id: str) -> LessonPlan:
    lesson = lesson_store.get_by_id(lesson_id)
    if not lesson:
        raise HTTPException(status_code=404, detail="Saved lecture not found.")
    return lesson


@app.patch("/api/lectures/{lesson_id}")
async def update_lecture(lesson_id: str, req: UpdateLectureRequest) -> dict:
    updated = lesson_store.update_metadata(
        lesson_id,
        title=req.lesson_title,
        custom_instructions=req.custom_instructions,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Saved lecture not found.")
    return summarize_lesson(updated)


@app.delete("/api/lectures/{lesson_id}")
async def delete_lecture(lesson_id: str) -> dict:
    deleted = lesson_store.delete(lesson_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Saved lecture not found.")
    return {"deleted": True, "lesson_id": lesson_id}


@app.post("/api/lectures/import")
async def import_lecture(lesson: LessonPlan) -> dict:
    if not lesson.lesson_id or not lesson.slides:
        raise HTTPException(status_code=400, detail="Lecture package is missing lesson_id or slides.")
    lesson_store.save(lesson)
    return summarize_lesson(lesson)


@app.put("/api/lessons/{session_id}/{lesson_id}/slides/{slide_id}", response_model=TeachingSlide)
async def update_slide_content(session_id: str, lesson_id: str, slide_id: str, updated: TeachingSlide) -> TeachingSlide:
    lesson = lesson_store.get(session_id, lesson_id) or lesson_store.get_by_id(lesson_id)
    if not lesson:
        raise HTTPException(status_code=404, detail="Lesson not found.")
    for i, sl in enumerate(lesson.slides):
        if sl.slide_id == slide_id:
            lesson.slides[i] = updated
            lesson_store.save(lesson)
            return updated
    raise HTTPException(status_code=404, detail="Slide not found.")


@app.post("/api/lessons/regenerate-slide", response_model=TeachingSlide)
async def regenerate_slide(req: RegenerateSlideRequest) -> TeachingSlide:
    lesson = lesson_store.get(req.session_id, req.lesson_id) or lesson_store.get_by_id(req.lesson_id)
    if not lesson:
        raise HTTPException(status_code=404, detail="Lesson not found.")
    doc = document_store.get_document(req.session_id, lesson.source_doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Source document not found.")
    try:
        return await regenerate_single_slide(doc, lesson, req)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/lessons/explain-slide", response_model=ExplainSlideVariantResponse)
async def explain_slide(req: ExplainSlideVariantRequest) -> ExplainSlideVariantResponse:
    lesson = lesson_store.get(req.session_id, req.lesson_id) or lesson_store.get_by_id(req.lesson_id)
    if not lesson:
        raise HTTPException(status_code=404, detail="Lesson not found.")
    doc = document_store.get_document(req.session_id, lesson.source_doc_id)
    try:
        return await explain_slide_variant(doc, lesson, req)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


# --- Milestone 4: Professional Presentation Themes, Validation & Editable PPTX Export ---

class ExportPptxRequest(BaseModel):
    session_id: str
    lesson_id: str
    theme: str | None = None


@app.get("/api/themes")
async def list_presentation_themes() -> dict:
    return {
        "themes": [{"id": k, "display_name": v.display_name} for k, v in THEMES.items()]
    }


@app.post("/api/lessons/{session_id}/{lesson_id}/validate-layout", response_model=LayoutValidationReport)
async def validate_lesson_layout(session_id: str, lesson_id: str) -> LayoutValidationReport:
    lesson = lesson_store.get(session_id, lesson_id) or lesson_store.get_by_id(lesson_id)
    if not lesson:
        raise HTTPException(status_code=404, detail="Lesson not found.")
    return validate_deck_layout(lesson)


@app.post("/api/export/pptx")
async def export_pptx(req: ExportPptxRequest):
    lesson = lesson_store.get(req.session_id, req.lesson_id) or lesson_store.get_by_id(req.lesson_id)
    if not lesson:
        raise HTTPException(status_code=404, detail="Lesson not found.")
    logo = KALAM_LOGO if KALAM_LOGO.exists() else None
    pptx_bytes, _ = export_lesson_to_pptx(
        lesson,
        theme_override=req.theme,
        logo_path=logo,
        asset_lookup=document_store.get_visual_asset,
    )
    safe_title = "".join(c if c.isalnum() or c in "-_" else "_" for c in lesson.lesson_title)[:48] or "Anna_GARRF_Lesson"
    return Response(
        content=pptx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
        headers={"Content-Disposition": f'attachment; filename="{safe_title}.pptx"'},
    )


# --- Milestone 5: Continuous Voice Teaching, Math Verbalization & Playback State ---

class InterruptPlaybackRequest(BaseModel):
    lesson_id: str
    slide_index: int
    segment_index: int
    question: str = ""


class ResumePlaybackRequest(BaseModel):
    lesson_id: str


@app.get("/api/tts/status")
async def tts_status() -> dict:
    return get_server_tts_capabilities()


@app.post("/api/tts/prepare")
async def prepare_tts_text(req: TTSPrepareRequest) -> dict:
    spoken = verbalize_math_text(req.text)
    segments = split_natural_sentences(spoken)
    return {
        "raw_text": req.text,
        "spoken_text": spoken,
        "segments": segments,
        "speed": req.speed,
        "capabilities": get_server_tts_capabilities(),
    }


@app.post("/api/tts")
async def synthesize_server_tts(req: TTSPrepareRequest):
    if importlib.util.find_spec("edge_tts") is None:
        raise HTTPException(
            status_code=501,
            detail="Server-side edge-tts is not installed; falling back to browser voice.",
        )
    if not (req.text or "").strip():
        raise HTTPException(status_code=400, detail="Text is required for speech synthesis.")
    try:
        audio_bytes, voice_used, cache_hit = await synthesize_studio_neural_mp3(
            text=req.text,
            accent=req.accent,
            gender=req.gender,
            explicit_voice=req.voice,
            speed=req.speed,
        )
        if not audio_bytes:
            raise HTTPException(status_code=503, detail="No audio returned by neural voice service.")
        return Response(
            content=audio_bytes,
            media_type="audio/mpeg",
            headers={
                "X-TTS-Voice": voice_used,
                "X-TTS-Cache": "hit" if cache_hit else "miss",
                "Cache-Control": "public, max-age=3600",
            },
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Studio neural voice unavailable ({exc}); use browser fallback.") from exc


@app.post("/api/teaching/prepare-narration")
async def prepare_teaching_narration(req: PrepareNarrationRequest) -> dict:
    lesson = lesson_store.get(req.session_id, req.lesson_id) or lesson_store.get_by_id(req.lesson_id)
    if not lesson:
        raise HTTPException(status_code=404, detail="Lesson not found in session.")
    prepared: list[PreparedSlideNarration] = prepare_lesson_narration(
        lesson, slide_id=req.slide_id, speed=req.speed
    )
    return {
        "session_id": req.session_id,
        "lesson_id": req.lesson_id,
        "slides": [s.model_dump() for s in prepared],
    }


@app.get("/api/sessions/{session_id}/playback/{lesson_id}", response_model=PlaybackCheckpoint)
async def get_playback_state(session_id: str, lesson_id: str) -> PlaybackCheckpoint:
    return playback_store.get(session_id, lesson_id)


@app.post("/api/sessions/{session_id}/playback", response_model=PlaybackCheckpoint)
async def save_playback_state(session_id: str, checkpoint: PlaybackCheckpoint) -> PlaybackCheckpoint:
    checkpoint.session_id = session_id
    return playback_store.save(checkpoint)


@app.post("/api/sessions/{session_id}/playback/interrupt", response_model=PlaybackCheckpoint)
async def interrupt_playback_for_qa(
    session_id: str, req: InterruptPlaybackRequest
) -> PlaybackCheckpoint:
    return playback_store.interrupt_for_question(
        session_id=session_id,
        lesson_id=req.lesson_id,
        slide_index=req.slide_index,
        segment_index=req.segment_index,
        question=req.question,
    )


@app.post("/api/sessions/{session_id}/playback/resume", response_model=PlaybackCheckpoint)
async def resume_playback_after_qa(
    session_id: str, req: ResumePlaybackRequest
) -> PlaybackCheckpoint:
    return playback_store.resume_from_interruption(session_id=session_id, lesson_id=req.lesson_id)


# Shared GARRF logo for preserved classroom header & password gate
KALAM_LOGO = ASSETS_DIR / "logo.jpeg"


@app.get("/assets/logo.jpeg")
async def get_garrf_logo():
    if KALAM_LOGO.exists():
        return FileResponse(str(KALAM_LOGO), media_type="image/jpeg")
    raise HTTPException(status_code=404, detail="Logo not found")


if ASSETS_DIR.exists():
    app.mount("/assets", StaticFiles(directory=str(ASSETS_DIR)), name="anna-assets")

if FRONTEND_DIR.exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="nextgen-frontend")
