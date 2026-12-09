# Anna GARRF AI — Technical Design & Milestone Progress

**Development Scope:** `ai-avatar-teaching-Nandu/nextgen/`  
**Baseline Preserved:** `../GarrfAnnaPdfRedear.html` (v49), `../assets/`, and `../experiments/` remain untouched.

---

## 1. Existing Implementation Reuse Analysis

| Capability | Existing Source | Reusable Function / Mechanism | Action in NextGen |
| --- | --- | --- | --- |
| PDF parsing & rendering | `GarrfAnnaPdfRedear.html`, `Anna_trial.html` | `pdfjsLib` (3.11.174), `loadPdfFile`, `buildBlocks`, `buildEquations`, `ocRenderPage` | Reuse PDF.js browser viewer; pair with Python extraction (PyMuPDF/Docling) in Milestone 2 |
| PPTX parsing | `Anna_trial.html` | `JSZip` XML parser `loadPptxFile` (`ppt/slides/slide*.xml` + notes) | Reuse/port to Python `python-pptx` + LibreOffice slide rendering in Milestone 2 |
| OCR | `GarrfAnnaPdfRedear.html`, `Anna_trial.html` | `Tesseract.js` v5 | Replace CDN dependency with local/backend OCR fallback in Milestone 2/8 |
| Math rendering | `Anna_trial.html`, `GRAFFanna_PPT.html` | `KaTeX` 0.16.11 (`renderMathIn`, `extractCleanLatex`) | Bundle local KaTeX assets offline; use in structured slide renderer (Milestone 4) |
| Local retrieval (RAG) | `GarrfAnnaPdfRedear.html`, `Anna_trial.html` | `kbSearch()` BM25 scorer (TF/IDF + phrase + title boosts) | Combine BM25 with local semantic embeddings (`BGE` / FAISS) in Milestone 2 |
| AI orchestration | `Anna_trial.html`, `GRAFFanna_PPT.html` | `callBestAI()`, `generateSlidesFromWorker()`, Indian Professor persona | Replace ad-hoc client `fetch` + `localStorage` keys with unified FastAPI provider layer (Milestone 1) |
| Lesson & deck building | `Anna_trial.html`, `GarrfAnnaPdfRedear.html` | `buildStepsForBlock()`, `buildLogicalDeck()`, `buildClassSlides()` | Upgrade to 8-stage hierarchical planner + validated slide JSON schema (Milestone 3) |
| Classroom & pointer | `Anna_trial.html`, `GarrfAnnaPdfRedear.html` | `ocRenderSlide()`, `renderStep()`, `#ocLaserDot`, `#ocDrawCv`, `#ocLoupe` | Upgrade to deterministic normalized-coordinate pointer targets (Milestone 6–7) |
| Speech synthesis | `GarrfAnnaPdfRedear.html`, `Anna_trial.html` | `getKokoro()` (`kokoro-js@1.2.1` ONNX) + `speakPhrases()` (`speechSynthesis`) | Move Kokoro-82M to local/cached offline execution with segment prefetch (Milestone 5) |
| Avatar poses & animation | `Anna_trial.html`, `GRAFFanna_PPT.html` | `setTeacherPose()`, `initAllPoses()`, `startLipAnimation()`, `setLipOpen()` | Reuse `../assets/anna*.png/jpeg`; tie gestures & lip states to speech playback (Milestone 6) |
| Export | `Anna_trial.html` | HTML, `.md`, `.csv`, `.mp4` (`mp4-muxer`), `.garrfmodule` ZIP | Add genuine editable `.pptx` export via `python-pptx 1.0.2` + PDF export (Milestone 4) |

---

## 2. Proposed Final Architecture

- **Deployment Model:** Localhost-first unified serving — FastAPI serves both REST/SSE APIs and the static modular frontend (`frontend/`) plus shared avatar assets (`../assets/`) from `http://127.0.0.1:8000` (eliminating `file://` CORS issues and `https://`→`http://` mixed-content blocks).
- **Hybrid AI Provider Layer (`backend/providers/`):**
  - **Mode A (Local Offline):** `OllamaProvider` (primary, `http://127.0.0.1:11434`) and `OpenAICompatibleProvider` (`llama.cpp` server adapter).
  - **Mode B (Campus / Institutional):** `OpenAICompatibleProvider` targeting institutional vLLM / Ollama endpoints with optional Bearer token, bounded concurrency (`asyncio.Semaphore`), request timeouts, and cancellation.
  - **Mode C (Online API):** `CloudProvider` adapters for Google Gemini, OpenAI, Anthropic, OpenRouter, and custom OpenAI-compatible APIs, gated by **explicit user consent** and in-memory-only API key handling.
  - **Strict Mode Isolation:** Never silently falls back from offline/campus modes to online cloud APIs.
- **Document & Pedagogical Pipeline (Milestones 2–7):** Normalized Document IR → Hybrid BM25 + Semantic RAG → 8-Stage Lesson Planner → Validated Slide JSON Schema → Deterministic Layout Engine + `python-pptx` Exporter → Kokoro-82M / Speech Engine → Synchronized Pointer & Prof. Anna Classroom.

---

## 3. Model & Hardware Compatibility Matrix

Verified local runtime on development machine: **Python 3.13.2**, **7.73 GB RAM**, **Intel(R) UHD Graphics** (no discrete NVIDIA GPU), **Ollama installed** with `qwen2.5-coder:1.5b` (986 MB).

| Profile | Target Hardware | Example Open-Weight Checkpoints (Ollama / vLLM) | Approx. RAM / VRAM (4-bit Q4_K_M) | Capabilities |
| --- | --- | --- | --- | --- |
| **Lightweight (CPU / 8 GB RAM)** | Laptop / Student PC (like current host) | `qwen2.5:1.5b-instruct`, `qwen2.5:3b-instruct`, `qwen2.5-coder:1.5b` (installed) | ~1.2–2.5 GB RAM | Text generation, Q&A, basic JSON (text-only) |
| **Balanced (16 GB RAM / 6–8 GB VRAM)** | Developer laptop / Mid-range GPU | `qwen2.5:7b-instruct`, `qwen2.5vl:7b` (vision) | ~5–6.5 GB | Full lesson planning, structured JSON, diagram/slide vision (`qwen2.5vl:7b`) |
| **Advanced (24–32 GB RAM / 12+ GB VRAM)** | Workstation / Pro GPU | `qwen2.5:14b-instruct`, `qwen2.5vl:7b` | ~9–11 GB | High-precision academic derivation & validation |
| **Campus GPU (24–48+ GB VRAM)** | Institutional Server (e.g., BITS vLLM) | `qwen2.5:32b-instruct` (AWQ/GPTQ), `qwen2.5vl:32b` | ~20–24+ GB VRAM | Multi-user concurrent teaching via vLLM |
| **High-Capacity Institutional** | Multi-GPU Cluster (80+ GB VRAM) | `qwen2.5:72b-instruct`, `qwen2.5vl:72b` | ~45+ GB VRAM | Campus-wide multi-department deployment |

*Note:* Official Qwen2.5 / Qwen2.5-VL open-weight models use Apache 2.0 (except 3B/72B Qwen License variants); exact runtime compatibility and license should be verified per checkpoint before institutional rollout.

---

## 4. External Dependency Inventory

### Currently Installed & Used in Milestone 1
| Dependency | Version | Purpose | License | Offline? | Required |
| --- | --- | --- | --- | --- | --- |
| Python | 3.13.2 | Backend runtime | PSF | Yes | Required |
| `fastapi` | 0.115.0 | REST API & static serving | MIT | Yes | Required |
| `uvicorn` | 0.30.0 | ASGI server | BSD-3-Clause | Yes | Required |
| `httpx` | 0.27.0 | Async HTTP client for Ollama/Campus/Cloud | BSD-3-Clause | Yes | Required |
| `pydantic` / `pydantic-settings` | 2.9.0 / 2.5.0 | Request/response & config validation | MIT | Yes | Required |
| `pytest` | 8.3.0 | Automated test suite | MIT | Yes | Dev/Test |
| `ollama` | Local CLI/Server | Local open-weight LLM runtime | MIT | Yes | Recommended (Mode A) |

### Planned for Milestones 2–8 (Not Yet Required for Milestone 1)
- `python-pptx` (`1.0.2` already installed) — Genuine `.pptx` export (Milestone 4)
- `pymupdf` (`fitz`) / `docling` — Server-side PDF text/figure/table extraction (Milestone 2)
- `sentence-transformers` (BGE) + `faiss-cpu` — Local semantic embeddings & vector index (Milestone 2)
- `kokoro` / `kokoro-onnx` — Local neural TTS (Milestone 5)
- Local bundled copies of `pdf.js`, `katex`, `jszip` — Eliminating CDN reliance in `frontend/` (Milestones 2–4, 8)
- `LibreOffice` (optional headless) — Complex `.pptx` visual slide rendering (Milestone 2/4)

---

## 5. Exact Development File Structure

```text
ai-avatar-teaching-Nandu/nextgen/
├── .env.example
├── DESIGN_AND_PROGRESS.md
├── README.md
├── requirements.txt
├── backend/
│   ├── __init__.py
│   ├── config.py
│   ├── main.py
│   ├── providers/
│   │   ├── __init__.py
│   │   ├── base.py
│   │   ├── cloud_providers.py
│   │   ├── compatible_provider.py
│   │   ├── ollama_provider.py
│   │   └── registry.py
│   └── schemas/
│       ├── __init__.py
│       └── ai.py
├── frontend/
│   ├── index.html
│   └── js/
│       ├── nextgen-bridge.js
│       ├── pointer-engine.js
│       └── teaching-controller.js
├── scripts/
│   ├── start_local.ps1
│   └── start_local.sh
└── tests/
    ├── __init__.py
    └── test_milestone1.py .. test_milestone6_e2e.py
```

---

## 6. Implementation Milestones

- **Milestone 0 (Completed):** Audit of existing GARRF-Anna/AI Acharya code & local environment (`Python 3.13.2`, `Ollama` + `qwen2.5-coder:1.5b`, `python-pptx 1.0.2`, 7.73 GB RAM CPU host).
- **Milestone 1 (Current):** FastAPI backend, unified provider abstraction (`Ollama`, `OpenAI-compatible/Campus`, `Gemini/OpenAI/Anthropic/OpenRouter`), model capability detection, explicit online consent, AI configuration UI, connection test, minimal inference endpoint, and automated tests.
- **Milestone 2:** PDF/PPTX extraction pipeline & hybrid BM25 + semantic RAG Q&A.
- **Milestone 3:** 8-stage AI lesson planner & validated teaching-slide JSON schema.
- **Milestone 4:** Presentation design system (themes/layouts) & genuine `.pptx` / PDF export.
- **Milestone 5:** Human-like teacher narration & local Kokoro-82M neural TTS with prefetching.
- **Milestone 6:** Synchronized normalized-coordinate live pointer, highlighting & Anna pose/lip animation.
- **Milestone 7:** Full interactive classroom UI, pause/interrupt Q&A, and lesson continuity.
- **Milestone 8:** Complete offline bundling (zero CDN dependencies), campus auth/TLS hardening & benchmarks.
- **Milestone 9:** Optional enhanced avatar video/lip-sync & domain fine-tuning evaluation.

---

## 7. Estimated Storage & Compute Requirements

- **Code & Static Assets:** < 20 MB (`nextgen/` + local JS/CSS bundles).
- **Local Lightweight Model (e.g. `qwen2.5:1.5b` / `3b`):** ~1–2.5 GB disk, ~2–4 GB RAM (runs on current 7.73 GB laptop).
- **Local Vision + Balanced Model (`qwen2.5vl:7b`):** ~5–6 GB disk, recommends 16 GB RAM or 6–8 GB VRAM.
- **Local Neural Voice + Embeddings (`Kokoro-82M` + `BGE-small`):** ~350–500 MB disk, ~1 GB RAM.
- **Campus GPU Server (vLLM `32B`):** ~20–25 GB VRAM (A100/L40/RTX 6000 class), serving multiple concurrent students.

---

## 8. Risks & Technical Limitations

1. **Host Hardware Constraint:** Current dev laptop has `7.73 GB` RAM and no discrete GPU, limiting local testing to `1.5B–3B` text models; `7B+` and `Qwen-VL` vision models will have slow CPU latency or require Campus/Online mode.
2. **GitHub Pages Static Hosting:** GitHub Pages (`garrf.in`) cannot execute Python/FastAPI directly; offline mode runs locally on `127.0.0.1:8000`, while hosted deployments require a separate backend server (Render/Fly/Campus VM) with CORS and authentication.
3. **LLM JSON Reliability:** Smaller quantized models (`1.5B–3B`) occasionally emit malformed JSON; Milestone 3 must enforce schema validation with bounded retries and deterministic fallback.
4. **Browser Security & Credentials:** Storing API keys in `localStorage` is insecure; NextGen keeps keys in memory only for the active browser session and never persists or logs them on disk.
5. **Offline CDN Dependencies in Legacy HTML:** Legacy files still pull `pdf.js`, `kokoro-js`, `KaTeX`, and Google Fonts from CDNs; `nextgen/frontend/` eliminates Google Fonts from Milestone 1 onward and will bundle local JS libraries before Milestone 8.

---

## 9. Local Installation & Campus Deployment Strategy

- **Personal Offline:** Install Python 3.11+ and Ollama, pull a hardware-matched model (`ollama pull qwen2.5:3b` or use existing `qwen2.5-coder:1.5b`), run `./scripts/start_local.ps1` (Windows) or `./scripts/start_local.sh` (Linux), and open `http://127.0.0.1:8000/`.
- **Campus (e.g., BITS):** Run vLLM (multi-user GPU) or Ollama behind an institutional reverse proxy (HTTPS + Bearer token auth), configure `CAMPUS_DEFAULT_URL` / UI Campus Mode, and enforce session isolation & concurrency limits (`MAX_CAMPUS_CONCURRENCY`).

---

## Progress Tracker

- **Completed:**
  - **Milestone 0:** Audit of existing GARRF-Anna/AI Acharya implementations and local runtime.
  - **Milestone 1 & 1A:** FastAPI backend, preserved original v59 classroom UI (`frontend/index.html` with `js/nextgen-bridge.js`), strictly two user-facing modes (`Anna GARRF AI` with `Anna GARRF 9B` / `Qwen/Qwen3.5-9B` Hugging Face local engine + `Online API` for Gemini/OpenAI/Anthropic/OpenRouter/Custom).
  - **Milestone 2:** Safe PDF (`pdfplumber`), PPTX (`python-pptx`), DOCX (`python-docx`), and TXT extraction into `DocumentIR`, session-isolated storage, upload security guards, and document-grounded BM25 + slide-aware RAG Q&A (`/api/documents/upload`, `/api/qa/ask`).
  - **Milestone 3:** Staged lesson planner (`backend/teaching/lesson_planner.py`), validated `LessonPlan`/`TeachingSlide` schemas, single-slide regeneration, and background job tracking (Workflow A PDF -> structured lesson; Workflow B PPTX -> preserved original slide content + per-slide scripts).
  - **Milestone 4:** Coordinated 5-theme presentation design system, overflow/density validator, and genuine editable `.pptx` export (`backend/presentations/pptx_exporter.py`) with native editable textboxes, charts, tables, flowcharts, speaker notes, and institutional logo.
  - **Milestone 5:** Academic math/Greek verbalizer & narration segmenter (`backend/teaching/playback.py`), playback state store (`/api/teaching/prepare-narration`, `/api/sessions/*/playback`, `/api/tts/prepare`), Kokoro-82M WASM + Web Speech fallback playback controller (`frontend/js/teaching-controller.js`), and mid-lecture student Q&A interruption + exact `(slide_index, segment_index)` resume.
  - **Milestone 6:** Synchronized `#ocLaserDot` & `.ng-active-highlight` live pointer (`frontend/js/pointer-engine.js`), semantic Prof. Anna pose/speaking synchronization, rich classroom visual rendering (`TeachingSlide` equations, tables, SVG charts, flowcharts), and consistent `Anna GARRF AI` / `Anna GARRF 9B` branding.
  - **Dual-Workflow & Hosted Cloudflare Architecture (`v0.2.0`):** Restored one-click offline **Basic PDF Reading (`📖 Read PDF`)** independent of AI keys/backends alongside **AI Teaching (`🎓 AI Teaching`)**; added CORS restriction, rate limiting, SSRF validation, optional Bearer staging gate, session TTL eviction, multi-environment routing (`frontend/config.json`), and reproducible **Cloudflare Containers + Worker** deployment configuration ([CLOUDFLARE_DEPLOYMENT.md](CLOUDFLARE_DEPLOYMENT.md), `Dockerfile.cloud`, `requirements-cloud.txt`, `cloudflare/`).
- **Real vs. Mocked Validation (`20/20` passing in `pytest` + Playwright browser verification):**
  - *Real:* Preserved classroom HTML, JS module loading & `/assets/{anna.png,logo.jpeg}` serving; offline Basic PDF Reader (`help_shm.pdf` 21p rendered & read aloud with `/api/*` returning `503`); `Anna GARRF 9B` readiness checks; CORS, SSRF guard, rate limit, auth gate & TTL eviction; real PDF/PPTX/DOCX/TXT extraction; Workflow B PPTX preservation; `python-pptx` `.pptx` round-trip; math verbalization & playback interrupt/resume APIs; BM25 RAG extractive Q&A; and headless Playwright verification.
  - *Mocked:* Online Gemini API chat, RAG LLM synthesis, and AI lesson/slide generation calls (`httpx.AsyncClient.post` / `provider.generate_structured_output` mocked with deterministic JSON payloads).
- **Remaining Milestones:** Cloudflare staging deployment (`wrangler login` + Workers Paid activation required), Milestone 7 (Live Online API & institutional GPU `Qwen/Qwen3.5-9B` validation), Milestone 8 (Backend hardening & institutional offline packaging).
- **Known Limitations / Blockers:** No live Cloudflare account login/API token or `Workers Paid` plan (`$5/mo`) on this machine; no live Online API key configured; local `Qwen/Qwen3.5-9B` weights (`~18-20 GB`, Apache-2.0) are not downloaded on this `7.73 GB` RAM host without GPU.

---

## 10. Version Management & Permanent Rollback Policy

| Checkpoint / Reference | Target Commit / Branch | Purpose |
| --- | --- | --- |
| `baseline-before-nandan` (tag) / `backup/pre-nandan` (branch) | `4ce2cca65c91693e5344f70b0db46e870dd02d31` | Immutable pre-Nandan original repository baseline prior to feature-based restructuring and `nextgen/` development |
| `nandan-development-v0.1.0` (tag) / `backup/nandan-v0.1.0` (branch) | `2422a0b15aad51132d190c476eded967540eca92` | Initial cleaned development checkpoint (Milestones 0–6 + UI refinement) |
| `nandan-development-v0.2.0` (tag) / `backup/nandan-v0.2.0` (branch) / `nandan-development` (branch) | Latest development checkpoint | Dual workflows (`📖 Read PDF` offline + `🎓 AI Teaching`), backend security hardening, & Cloudflare Containers deployment config |

- **Unambiguous Rollback Definition — *"Rollback to before Nandan touched the repository"*:** Refers strictly to restoring the complete tracked snapshot at tag `baseline-before-nandan` (`4ce2cca65c91693e5344f70b0db46e870dd02d31`, pre-restructuring & pre-`nextgen/`), while keeping `nandan-development-v0.1.0` / `v0.2.0` intact for future recovery.
- **GitHub Synchronization Policy:** Because `main` deploys the live institutional website (`CNAME: garrf.in`), incomplete development checkpoints are preserved on `nandan-development` and `backup/nandan-v0.2.0` while `origin/main` remains untouched until production readiness.
