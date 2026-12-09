# Anna GARRF AI — Intelligent Classroom & Presentation Platform

FastAPI + preserved Prof. GARRF-Anna Classroom UI featuring offline browser PDF reading, PDF/PPTX extraction, AI-guided lesson planning, editable `.pptx` export, synchronized voice/pointer teaching, document-grounded RAG Q&A, Online AI API adapters, and Hugging Face `Anna GARRF 9B` (`Qwen/Qwen3.5-9B`) institutional local model architecture.

---

## Deploy on Render

This repository includes [`render.yaml`](render.yaml), [`Dockerfile`](Dockerfile), [`requirements-cloud.txt`](requirements-cloud.txt), and [`.python-version`](.python-version) (`3.12.7`) for direct deployment on **Render**:

### Option A — Blueprint (`render.yaml`)
1. Go to **Render Dashboard → New → Blueprint**.
2. Select **`sainandan028-max/anna-garrf-ai`** (branch `main`).
3. Click **Apply** (`requirements-cloud.txt`, `uvicorn backend.main:app --host 0.0.0.0 --port $PORT`, `DEPLOYMENT_PROFILE=cloud_hosted`, health check `/api/health`).

### Option B — Manual Web Service (Python)
- **Build Command:** `pip install --upgrade pip && pip install -r requirements-cloud.txt`
- **Start Command:** `uvicorn backend.main:app --host 0.0.0.0 --port $PORT`
- **Health Check Path:** `/api/health`
- **Environment Variables:**
  - `DEPLOYMENT_PROFILE` = `cloud_hosted`
  - `PYTHON_VERSION` = `3.12.7`

### Option C — Docker Web Service
- **Dockerfile Path:** `./Dockerfile` (exposes `$PORT` automatically with `assets/`, `backend/`, and `frontend/` bundled).

> **Note:** Render's hosted build uses `requirements-cloud.txt` (without heavy PyTorch / `Qwen3.5-9B` weights), so configure an **Online API** provider key (Gemini, OpenAI, Anthropic, OpenRouter, or OpenAI-compatible) inside the classroom **Configure AI** dialog, or use **Read PDF** offline in-browser without an API key.

---

## Run Locally

```powershell
pip install -r requirements.txt
.\scripts\start_local.ps1
```
Open `http://127.0.0.1:8000/`.

Run automated tests:
```powershell
python -m pytest tests -v
```
