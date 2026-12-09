# AI Avatar Teaching, PDF & PPT — Technical Investigation & Handover Report

**Prepared for:** Nandu  
**Scope:** Complete read-only investigation and organization of the GARRF AI Avatar Teaching, PDF processing, and PPT/Slide presentation implementations.

---

## 1. Capability Verification Matrix

| Requested Functionality | Implementation Status | Verified Mechanism in Repo |
| --- | --- | --- |
| PDF uploading | **Implemented** | `<input type="file">` accepting `.pdf` (plus `.docx`, images) in active & experimental studios |
| PDF reading & text extraction | **Implemented** | `pdfjsLib` (`pdf.js` 3.11.174) parses pages, text blocks, and equations; `Tesseract.js` fallback OCR |
| AI-based document understanding | **Implemented (Hybrid)** | Local extractive heuristics (`extractive`, `distillToSlide`) + optional remote LLM/Worker/Ollama calls |
| PDF-to-PPT generation | **Partial (Browser Slides Only)** | Builds in-browser slide decks (`buildClassSlides`, `buildLogicalDeck`, `generateSlidesFromWorker`); exports Offline HTML, `.md`, `.csv`, `.mp4`, `.garrfmodule`. **No `.pptx` generator (`PptxGenJS`) exists.** |
| PPT uploading & processing | **Experimental Only** | `JSZip` `.pptx` XML parser (`loadPptxFile` in v59 `Anna_trial.html` & `AIAcharya*.html`); **not in active v49** |
| AI-generated educational explanations | **Implemented** | Stepwise lesson breakdowns (`renderStep`, `ask`, `callClassroomAI`, worker prompts) |
| Avatar-based teaching | **Experimental (`v52`–`v73`)** | 2D Prof. GARRF-Anna pose rig (`anna*.png/jpeg` or embedded base64) moving across board elements |
| Slide-by-slide teaching & presentation | **Implemented** | Classroom Mode (`openClassMode`, `ocRenderSlide`, `ocSpeak`) & Studio Deck (`stLoadDeck`, `stSaveDeck`) |
| Text-to-speech & voice generation | **Implemented** | Browser Web Speech API (`speechSynthesis`, `SpeechSynthesisUtterance`) + `SpeechRecognition` voice Q&A |
| Avatar animation & lip synchronization | **Simulated / Separate Offline Demo** | Browser versions animate CSS/DOM mouth & poses on speech timers (`startLipAnimation`, `pulseLip`); offline `Wav2Lip` video generation is a separate Colab notebook in `videos/lipsync-studio/` |
| API integrations | **Implemented (Configurable)** | Cloudflare Worker (`https://garrfclass.annamdas-ntu.workers.dev/`), `/api/prof-anna`, Ollama `/api/chat`, optional Gemini/OpenAI/Anthropic client config |

---

## 2. User-Facing Entry Points & Navigation Trace

1. **Main Website (`index.html`)** → links to `https://garrf.in/kalam-zero-lab/` (`kalam-zero-lab/index.html`) and `https://garrf.in/WhatsGARRF/` (`WhatsGARRF/index.html`).
   - *Note:* `index.html` also links to `https://garrf.in/ai-avatar/index.html`, which is **AI Maa** (a 200-hour Project Title Generator using `Transformers.js` + `avatar.gif`), **not** the PDF/PPT avatar teacher.
2. **Kalam Zero Lab Hub (`kalam-zero-lab/index.html`)** → card button at line ~2261 labeled *"Research Assistant: GARRF ANNA, AI Teacher (to be tested in Singapore)"* links directly to `../ai-avatar-teaching-Nandu/GarrfAnnaPdfRedear.html`.
3. **WhatsGARRF Directory (`WhatsGARRF/index.html`, `WhatsGARRF/garrf_knowledge_base.json`)** → links directly to `https://garrf.in/ai-avatar-teaching-Nandu/GarrfAnnaPdfRedear.html`.
4. **Final Active Teaching Interface:** `ai-avatar-teaching-Nandu/GarrfAnnaPdfRedear.html` (`Prof. GARRF-Anna v49 Studio`, single self-contained HTML file).

---

## 3. End-to-End Workflow Traces

### Workflow A — PDF Upload and AI Explanation
1. **Upload:** User selects `.pdf` (or `.docx`/images) via `#file` in `GarrfAnnaPdfRedear.html` (and variants).
2. **Parsing & Text Extraction:** `loadPdfFile()` invokes `pdfjsLib.getDocument(...)`, iterates pages, extracts text items into structured blocks (`buildBlocks`), detects equations (`buildEquations`), and renders pages onto `<canvas>` (`ocRenderPage`).
3. **AI Processing & Explanation:** `analysePDF()` / `extractive()` builds local section summaries; when `CFG.endpoint` (Cloudflare Worker / `/api/prof-anna`) or `CFG.ollamaUrl` (`/api/chat`) is configured, `ask()` / `callClassroomAI()` sends extracted context to generate structured teaching steps (`renderStep`).
4. **Speech & Avatar Presentation:** `speakPhrases()` / `ocSpeak()` speaks steps via `window.speechSynthesis` (preferring `en-IN` voices via `pickVoices()`). In experimental `v52`–`v73`, `startLipAnimation()` / `setLipOpen()` and `setTeacherPose()` animate the 2D Prof. GARRF-Anna sprite alongside the board.

### Workflow B — PDF-to-PPT Generation
1. **PDF Extraction & Summarization:** `analysePDF()` / `cleanPdfText()` extracts section text and equations.
2. **Slide Deck Construction:**
   - v49 (`GarrfAnnaPdfRedear.html`): `buildClassSlides(mode)` builds an in-memory array of slide objects (`OC.slides`, `ST.slides`).
   - v59 (`Anna_trial.html`): `buildLogicalDeck(mode, targetMinutes, scopeAll)` structures timed lecture decks.
   - v73 (`GRAFFanna_PPT.html`): `generateSlidesFromWorker()` calls the Cloudflare Worker (`https://garrfclass.annamdas-ntu.workers.dev/`) to generate slides + LaTeX (`extractCleanLatex`, KaTeX), with `buildLocalFallbackSlides()` offline fallback.
3. **Preview & Export (Important Finding):** Slides are presented **in the browser** (`ocRenderSlide`, `renderSlide`). Exports in v49/v59 support **Portable Offline HTML** (`#exRunHtml`), **Markdown** (`.md`), **Anki CSV** (`.csv`), **MP4 Video** (`mp4-muxer`), and **`.garrfmodule` ZIP** (`Anna_trial.html`). **No `.pptx` file generation exists in the repository.**

### Workflow C — PPT Upload and AI Teaching
1. **PPTX Upload:** Present only in experimental files (`Anna_trial.html`, `GARRF_ANNATRIAL1.html`, `GARRFannaAIteacher.html` via `#presentationFiles`, and `AIAcharya*.html` via `#directMultiPicker` / `#filePicker`). **Not present in active v49 `GarrfAnnaPdfRedear.html`.**
2. **Slide Extraction:** `loadPptxFile(file)` uses `JSZip` to read `ppt/slides/slide*.xml` and `ppt/notesSlides/notesSlide*.xml`, extracting slide titles, bullet text, and speaker notes into the unified document state (`S.doc`).
3. **Teaching, Voice & Navigation:** Extracted slides feed into the same `buildClassSlides()` / `ocRenderSlide()` / `speakPhrases()` / `setTeacherPose()` classroom pipeline for slide-by-slide voice narration and Q&A.

---

## 4. File Inventory & Experimental Lineages Inside `ai-avatar-teaching-Nandu/`

- **Active Entry Point:** `GarrfAnnaPdfRedear.html` (v49)
- **Exclusive Assets (`assets/`):** `anna.png`, `anna_attention.jpeg`, `anna_open.jpeg`, `anna_point.jpeg`, `anna_thumbs.jpeg`, `legacy-product/ANNA.png`
- **Experimental Lineage 1 (`experiments/garff-anna-avatar-ppt/`):**
  - `Anna_trial.html`, `GARRF_ANNATRIAL1.html`, `GARRFannaAIteacher.html` (v59 — ~2.38 MB each with embedded base64 pose assets, `JSZip` `.pptx` upload, multi-provider AI config, `.garrfmodule` & MP4 export)
  - `GRAFFanna_PPT.html` (v73 — Cloudflare Worker slide generator + KaTeX + 4 Anna poses)
  - `GarrfAnnaPdfRedearAIonlineAnna.html`, `GARRF_ANNAfullhands.html`, `GarrfAnnaPDF.html` (v52–v53 — DOM lip-animation rig + pose sprites)
- **Experimental Lineage 2 (`experiments/garff-anna-pdf-versions/`):**
  - `GarrfAnnaPdfRedear1.html`, `GarrfAnnaPdfRedear2.html`, `GarrfAnnaPdfRedear5.html`, `GarrfAnnaPdfRedearAIonline.html`, `GARRFannaAI.html` (4-byte placeholder), `class/index.html` (v50)
- **Experimental Lineage 3 (`experiments/ai-acharya/`):**
  - `AIAcharya.html`, `AIAcharyaOK.html`, `AIAcharyaOK1.html`, `AIAcharya_Research.html`, `AIAcharya_Research1.html`, `AIAcharya_Research2.html`, `AIAcharya_Research3.html`, `AIAcharyapdf.html`, `AIAcharyapdfexcel.html`, `teachingbot.html`

---

## 5. Related Implementations Remaining Outside This Folder
- `kalam-zero-lab/assets/logo.jpeg`, `images/logo.jpeg`, `ai_assistants/prakruthi.html` — Shared site branding and assistant links.
- `ai-avatar/index.html` — *AI Maa* project title generator (unrelated workflow).
- `ai-avatar/experiments/avatar.html` & `videos/index.html` — *Dr. Venu AI* looped-video Q&A prototypes.
- `videos/lipsync-studio/Dr_Venu_AI_LipSync_Today.ipynb` — Offline Google Colab `Wav2Lip` experiment.
