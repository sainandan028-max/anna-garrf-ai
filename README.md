# Anna GARRF AI (`ai-avatar-teaching-Nandu/nextgen`)

Intelligent Classroom Teaching, Editable PowerPoint Generation, Document-Grounded Q&A & Live Avatar Platform.

## Quick Start (Windows / Linux)

1. **Prerequisites:** Python 3.11+ (`pip install -r requirements.txt` — dependencies are already satisfied if using the workspace Python 3.13 environment) and optionally [Ollama](https://ollama.com/) for local offline inference.
2. **Pull a local model (optional if `qwen2.5-coder:1.5b` is already installed):**
   ```bash
   ollama pull qwen2.5:1.5b
   ```
3. **Start the unified local server (FastAPI backend + frontend):**
   - **Windows PowerShell:**
     ```powershell
     cd ai-avatar-teaching-Nandu\nextgen
     .\scripts\start_local.ps1
     ```
   - **Linux / macOS:**
     ```bash
     cd ai-avatar-teaching-Nandu/nextgen
     chmod +x scripts/start_local.sh
     ./scripts/start_local.sh
     ```
4. Open `http://127.0.0.1:8000/` in your browser.

## Execution Modes (Two User-Facing Choices)
- **Option 1 — `Anna GARRF AI` (`Anna GARRF 9B`):** Integrated local multimodal teaching engine powered by `Qwen/Qwen3.5-9B` (`Apache-2.0`, `backend/local_ai/`, Hugging Face Transformers + PyTorch, offline `local_files_only=True`). To prepare weights on an institutional workstation/GPU server with >= 22 GB free disk space:
  ```powershell
  python -m backend.local_ai.download_garrf_anna_model --approve-download
  ```
- **Option 2 — `Online API`:** Supports Google Gemini, OpenAI, Anthropic, OpenRouter, or custom OpenAI-compatible APIs. Requires **explicit user consent** in the classroom AI settings modal; API keys are held in browser/request memory only and never persisted to `localStorage` or logged on disk.

## Key Capabilities Implemented (Milestones 1–6)
- **Preserved v59 Classroom Studio (`frontend/index.html`):** Green chalkboard, Prof. Anna 5-pose rig, `#ocLaserDot`, `#ocDrawCv`, student Q&A overlay, and AI/Picture Setup dialog.
- **Document Intelligence & Hybrid RAG (`backend/documents/`, `backend/retrieval/`):** Real extraction for PDF (`pdfplumber`), PPTX (`python-pptx`), DOCX (`python-docx`), and TXT; BM25 + slide-aware grounded Q&A.
- **Staged Lesson Planner (`backend/teaching/lesson_planner.py`):** Workflow A (PDF/DOCX -> outline, chapters, diverse layouts, narration scripts) and Workflow B (Uploaded PPTX -> preserves original slide order/content while generating teaching scripts).
- **Presentation Themes & Editable PPTX Export (`backend/presentations/`):** 5 themes (`garrf_institutional`, `modern_academic`, `engineering_technical`, `dark_classroom`, `minimal_professional`), overflow validator, and genuine editable `.pptx` export with native shapes, charts, tables, flowcharts, and speaker notes.
- **Continuous Voice Teaching & Synchronized Live Pointer (`backend/teaching/playback.py`, `frontend/js/teaching-controller.js`, `frontend/js/pointer-engine.js`):** Academic math/Greek verbalizer, deterministic playback state machine, Kokoro-82M WASM prefetch + Web Speech synthesis fallback, live `#ocLaserDot` + element highlight tracking, Prof. Anna pose/speaking sync, and mid-lecture student Q&A interruption with exact `(slide_index, segment_index)` resume.

## Running Tests
```powershell
cd ai-avatar-teaching-Nandu\nextgen
python -m pytest tests -v
```

See [DESIGN_AND_PROGRESS.md](DESIGN_AND_PROGRESS.md) for the complete architecture, hardware matrix, and milestone plan.
