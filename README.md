# Anna GARRF AI / ACHARYA — Authoritative Project Guide

Self-contained workspace for **Anna GARRF AI** (preserved Prof. Anna classroom studio, browser PDF reader, genuine PDF-to-PPTX lesson generation, progressive blackboard teaching, semantic pointer, continuous voice playback, document-grounded Q&A, persistent Lecture Library, Online API providers, and local Hugging Face `Anna GARRF 9B` architecture).

> Open **this folder** (`Anna-GARRF-AI-Nandu/`) directly in Antigravity or VS Code for development. It operates independently of any external GARRF production website repository.

---

## 1. Authoritative Sources of Truth

| Subsystem | Authoritative File(s) |
| --- | --- |
| **Frontend Entry Point** | `frontend/index.html` (sole active HTML entry point, served at `/`) |
| **Frontend Runtime Config** | `frontend/config.json` |
| **Teaching Controller, Timer & Progressive Blackboard** | `frontend/js/teaching-controller.js` |
| **Semantic Surface-Aware Pointer Engine** | `frontend/js/pointer-engine.js` |
| **Persistent Lecture Library (IndexedDB v2)** | `frontend/js/lecture-library.js` |
| **API Bridge, Verified AI Guard & Guided Prep** | `frontend/js/nextgen-bridge.js` |
| **Backend Entry Point (Local & Cloud/Render)** | `backend/main.py` (`backend.main:app`) |
| **Settings, SSRF Guard & Security** | `backend/config.py` |
| **Document Extraction (PDF/PPTX/DOCX/TXT + SHA-256)** | `backend/documents/extractor.py`, `backend/documents/session_store.py` |
| **Lesson Planner, Continuity Guard & Semantic Targets** | `backend/teaching/lesson_planner.py`, `backend/teaching/prompts.py` |
| **Persistent Lecture Store & Jobs** | `backend/teaching/lesson_store.py` (local disk JSON under `data/lectures/`; session-memory in cloud mode) |
| **Speech Verbalizer & Playback State** | `backend/teaching/playback.py` |
| **Editable `.pptx` Generation & Themes** | `backend/presentations/pptx_exporter.py`, `themes.py`, `validator.py` |
| **AI Provider Abstraction (Two Strict Modes)** | `backend/providers/registry.py`, `base.py`, `cloud_providers.py`, `compatible_provider.py`, `huggingface_provider.py` |
| **Local `Anna GARRF 9B` Engine** | `backend/local_ai/` (`model_config.py`, `hardware_detection.py`, `inference_engine.py`, `model_manager.py`, `download_garrf_anna_model.py`) |
| **RAG Retrieval & Chunking** | `backend/retrieval/chunker.py`, `backend/retrieval/rag.py` |
| **Active Shared Assets (Logo + 5 Anna Poses)** | `assets/{logo.jpeg, anna.png, anna_attention.jpeg, anna_open.jpeg, anna_point.jpeg, anna_thumbs.jpeg}` |
| **Cloud Container Deployment** | `Dockerfile.cloud`, `requirements-cloud.txt`, `cloudflare/{wrangler.jsonc, src/worker.js}`, `CLOUDFLARE_DEPLOYMENT.md` |

> **Do not edit files in `historical/` for active features.** `historical/` contains preserved legacy prototypes and the reference baseline (`GarrfAnnaPdfRedear.html`), excluded from runtime serving and `Dockerfile.cloud`.

---

## 2. Directory Structure

```text
Anna-GARRF-AI-Nandu/
├── assets/                   # Active runtime sprites (5 Prof. Anna poses + GARRF logo.jpeg)
├── backend/                  # FastAPI application (Python 3.11+)
│   ├── main.py               # REST/SSE APIs, security middleware, static & /assets mounting
│   ├── config.py             # Settings, CORS, rate limit, SSRF validation, MODEL_PROFILES
│   ├── documents/            # Safe PDF/PPTX/DOCX/TXT extraction + TTL session store
│   ├── local_ai/             # Direct Hugging Face Qwen/Qwen3.5-9B local engine & downloader
│   ├── presentations/        # 5 themes, layout validator, editable python-pptx exporter
│   ├── providers/            # Two-mode provider adapters (Online API + Anna GARRF 9B / Institutional)
│   ├── retrieval/            # Chunking + BM25 slide-aware RAG
│   ├── schemas/              # Pydantic schemas (AI, documents, lessons, segments)
│   └── teaching/             # Lesson planner, prompts, continuity guard, playback, lecture store
├── cloudflare/               # Staging Cloudflare Workers + Containers config
├── frontend/
│   ├── index.html            # Sole active classroom UI (warm charcoal, ivory, gold, green blackboard)
│   ├── config.json           # Runtime API base URL & deployment profile
│   └── js/
│       ├── pointer-engine.js       # Surface-aware semantic laser & highlight engine
│       ├── teaching-controller.js  # Progressive blackboard, pause-aware timer & playback state machine
│       ├── lecture-library.js      # Persistent Lecture Library (IndexedDB v2 + zero-regen replay)
│       └── nextgen-bridge.js       # Two-mode AI config, verified connection guard, async jobs, guided prep
├── historical/               # Isolated historical archive (v49 baseline, prototypes, legacy-product/ANNA.png)
├── scripts/
│   ├── start_local.ps1       # Windows PowerShell launcher
│   └── start_local.sh        # Linux/macOS launcher
├── tests/                    # Automated pytest suite (26 tests) + conftest.py + fixtures/help_shm.pdf
├── .env.example
├── .gitignore
├── CLOUDFLARE_DEPLOYMENT.md
├── DESIGN_AND_PROGRESS.md
├── Dockerfile.cloud
├── README.md
├── requirements.txt
└── requirements-cloud.txt
```

---

## 3. Startup & Deployment Commands

- **Windows PowerShell:**
  ```powershell
  .\scripts\start_local.ps1
  ```
- **Linux / macOS:**
  ```bash
  ./scripts/start_local.sh
  ```
- **Direct uvicorn (also used in `Dockerfile.cloud`):**
  ```powershell
  python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
  ```
- Open `http://127.0.0.1:8000/` in your browser.
- **Dependencies:**
  - Local full stack: `pip install -r requirements.txt` (optional local 9B PyTorch stack is commented inside `requirements.txt` — weights are never auto-downloaded).
  - Hosted/cloud lightweight backend: `requirements-cloud.txt`.

---

## 4. Workflows & Two AI Execution Modes

- **Document Reader (`📖 Read PDF`):** Works completely in-browser with zero AI key or backend requirement (PDF.js, bookmarks, OCR, Web Speech reading, reading pointer).
- **AI Teaching (`🎓 AI Teaching`):** Guided preparation dialog with manual lecturer instructions, academic level, focus options, outline preview (`/api/lessons/outline`), non-blocking async job progress (`/api/lessons/generate-async`), split-screen classroom (Left: Generated Slide / Original Doc; Right: Prof. Anna + Progressive Green Blackboard), pause-aware live timer, and interactive slide jump.
- **Lecture Library (`📚 Library`):** Replays prepared lectures directly across reloads without AI regeneration. Saves to browser IndexedDB v2 and (on local non-cloud deployments) `data/lectures/`. API keys/credentials are never saved.
- **AI Mode 1 — `Anna GARRF AI`:** Local `Qwen/Qwen3.5-9B` engine (`python -m backend.local_ai.download_garrf_anna_model --approve-download` on capable institutional hardware).
- **AI Mode 2 — `Online API`:** Gemini, OpenAI, Anthropic, OpenRouter, or custom OpenAI-compatible endpoints. Requires explicit consent, session-only key, and verified **Test Connection**.

---

## 5. Automated Testing

```powershell
python -m pytest tests -v
```

`tests/conftest.py` isolates `LessonStore` persistence to a temporary directory so running tests never pollutes `data/lectures/`.

- `test_milestone1.py` .. `test_milestone7_cloud_security.py`: UI serving, assets, two-mode isolation, extraction, RAG, Workflow A/B, editable `.pptx` export, playback/interrupt/resume, CORS/SSRF/rate-limit/TTL security.
- `test_master_improvements.py`: Repetitive greeting stripping, semantic pointer & `"none"` surface resolution, full PDF page coverage, custom instructions, disk persistence across restarts, and zero leaked secrets.
