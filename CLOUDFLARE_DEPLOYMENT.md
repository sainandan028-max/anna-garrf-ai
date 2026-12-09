# Cloudflare Infrastructure Investigation & Deployment Guide (`Anna GARRF AI`)

## 1. Existing Cloudflare Infrastructure Discovered in GARRF Repo
- `https://garrfclass.annamdas-ntu.workers.dev/` (referenced in `Anna_trial.html` / `experiments/`) — existing inference/search Worker maintained outside this Git repo in the founder's Cloudflare account; source code is not stored in GitHub.
- `https://human-mad.venuannamdas1976.workers.dev/`, `https://bitter-poetry-a598.venuannamdas1976.workers.dev`, and `WhatsGARRF/experiments/worker.js` — WhatsGARRF signaling/chat Workers unrelated to PDF/PPTX classroom processing.
- **Website Hosting:** `CNAME` (`garrf.in`) deploys static HTML/CSS/JS via GitHub Pages from branch `main`. Pushing Python backend files to GitHub Pages does not run a Python server.

## 2. Cloudflare Runtime Compatibility Analysis
| Option | Python/FastAPI Compatibility | Verdict |
| --- | --- | --- |
| **Existing JS Worker (`garrfclass`)** | JS proxy/Workers AI only; cannot execute Python `pdfplumber` or `python-pptx` natively. | **Keep untouched** (`Option A` insufficient alone). |
| **Cloudflare Python Workers (Pyodide WASM)** | Edge sandbox (Free `10 ms` CPU limit; C-extension deps such as `lxml` in `python-pptx` & `pdfplumber` fail or hit Pyodide limits). | **Not compatible** without rewriting core Python libraries. |
| **Cloudflare Containers + Worker Router (`Option C`, Selected)** | Full Linux Docker image (`Dockerfile.cloud` + `requirements-cloud.txt`) runs FastAPI, `pdfplumber`, `python-pptx`, `python-docx`, `pillow`, `matplotlib`. | **Selected** (staging-first, zero changes to existing Workers). |

## 3. Data Flows by AI Execution Mode
1. **Basic PDF Reading (`📖 Read PDF` — Both Local & Hosted):** Runs 100% in browser (`PDF.js` + Web Speech + `#prof` pointer + `.hlbox` highlight). Works without any AI API key or hosted backend.
2. **Hosted Website + `Online API` Mode:** Browser (`https://garrf.in`) → Cloudflare Container FastAPI backend (`DEPLOYMENT_PROFILE=cloud_hosted`, SSL/HTTPS, CORS restricted, rate-limited, temporary session TTL) → External Online AI Provider (user's session API key + explicit consent).
3. **Hosted Website + `Anna GARRF AI` (Local 9B Mode):** Browser mediates local inference requests to the institution's/user's local companion (`http://127.0.0.1:8000/api/chat`, `local_files_only=True`, direct Hugging Face `Qwen/Qwen3.5-9B`). Cloudflare never accesses the user's `localhost` directly.
4. **Completely Offline Institutional Edition:** Runs frontend, FastAPI, `pdfplumber`/`python-pptx`, voice, and `Anna GARRF 9B` locally with zero Cloudflare dependency.

## 4. Account Prerequisites, Cost & Rollback
- **Prerequisites:** Cloudflare account login (`wrangler login`), **Workers Paid** subscription (`$5/mo` base + active container vCPU/RAM/disk usage), and Docker Desktop/engine for building `Dockerfile.cloud`.
- **Staging Deploy Command:**
  ```powershell
  cd ai-avatar-teaching-Nandu\nextgen\cloudflare
  npx wrangler secret put BACKEND_ACCESS_TOKEN   # optional staging bearer gate
  npx wrangler deploy
  ```
- **Connect Static Frontend:** Update `frontend/config.json` (`"backendUrl": "https://anna-garrf-ai-backend-staging.<your-subdomain>.workers.dev"`).
- **Cloudflare Rollback:** `npx wrangler rollback` inside `cloudflare/` rolls back the Worker/Container independently of GitHub commits.
