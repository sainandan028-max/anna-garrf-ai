/* Anna GARRF AI NextGen Bridge — Two-Mode AI, Document RAG, Lesson Generation, Editable PPTX & Continuous Teaching */
(() => {
  const SESSION_ID = "garrf-session-" + Math.random().toString(36).slice(2, 10);
  const ONLINE_CATALOG = {
    gemini: { suggestions: ["gemini-2.5-flash", "gemini-2.5-pro"], baseUrl: "", needsBase: false },
    openai: { suggestions: ["gpt-4o-mini", "gpt-4o"], baseUrl: "https://api.openai.com/v1", needsBase: false },
    anthropic: { suggestions: ["claude-sonnet-4-20250514", "claude-3-5-haiku-latest"], baseUrl: "", needsBase: false },
    openrouter: { suggestions: ["qwen/qwen-2.5-7b-instruct", "openai/gpt-4o-mini"], baseUrl: "https://openrouter.ai/api/v1", needsBase: true },
    custom_openai: { suggestions: [], baseUrl: "", needsBase: true },
  };

  // In-memory state only — API keys are NEVER written to localStorage or sessionStorage
  const NG = {
    mode: "online_api",
    onlineProvider: "",
    onlineModel: "",
    onlineBaseUrl: "",
    apiKey: "",
    explicitConsent: false,
    connectionVerified: false,
    localStatus: null,
    deploymentInfo: null,
    backendUrl: "",
    localCompanionUrl: "http://127.0.0.1:8000",
    hostedAppUrl: "https://garrf.in",
    backendStatus: window.location.protocol === "file:" ? "direct_file" : "checking",
    uploadedDocs: new Map(), // filename -> { doc_id, file_type, title }
    uploadedFiles: new Map(), // filename -> File
    syncedDocsByTarget: new Map(), // targetKey -> Set(docKey)
    activeFilename: null,
    activeDocId: null,
    activeLesson: null,
    selectedTheme: "garrf_institutional",
  };

  const g = (id) => document.getElementById(id);

  function useLocalCompanion() {
    return Boolean(NG.deploymentInfo && NG.deploymentInfo.cloud_hosted && NG.mode === "garrf_anna_ai");
  }

  function currentApiTargetKey() {
    return useLocalCompanion() ? "local_companion" : "hosted_or_default";
  }

  function apiUrl(path) {
    if (useLocalCompanion() && path !== "/api/deployment-info") {
      return `${NG.localCompanionUrl.replace(/\/+$/, "")}${path}`;
    }
    const base = (NG.backendUrl || "").trim().replace(/\/+$/, "");
    return base ? `${base}${path}` : path;
  }

  function apiFetch(path, options = {}) {
    if (window.location.protocol === "file:" && !NG.backendUrl) {
      return Promise.reject(
        new Error("Direct file:// mode: Basic PDF Reader works offline, open hosted app or local server for AI Teaching.")
      );
    }
    return fetch(apiUrl(path), options);
  }
  window.ngApiFetch = apiFetch;

  async function loadDeploymentConfig() {
    const inlineCfg = window.ANNA_GARRF_CONFIG || {};
    if (inlineCfg.backendUrl) NG.backendUrl = String(inlineCfg.backendUrl).trim();
    if (inlineCfg.localCompanionUrl) NG.localCompanionUrl = String(inlineCfg.localCompanionUrl).trim();
    if (inlineCfg.hostedAppUrl) NG.hostedAppUrl = String(inlineCfg.hostedAppUrl).trim();

    if (window.location.protocol !== "file:") {
      try {
        const res = await fetch("config.json", { cache: "no-store" });
        if (res.ok) {
          const cfg = await res.json();
          if (cfg.backendUrl) NG.backendUrl = String(cfg.backendUrl).trim();
          if (cfg.localCompanionUrl) NG.localCompanionUrl = String(cfg.localCompanionUrl).trim();
          if (cfg.hostedAppUrl) NG.hostedAppUrl = String(cfg.hostedAppUrl).trim();
        }
      } catch {}
    }

    try {
      const diRes = await apiFetch("/api/deployment-info");
      if (diRes.ok) {
        NG.deploymentInfo = await diRes.json();
        NG.backendStatus = "connected";
      } else {
        NG.backendStatus = "offline";
      }
    } catch {
      if (NG.backendStatus !== "direct_file") NG.backendStatus = "offline";
    }
  }

  function buildProviderConfig() {
    if (NG.mode === "garrf_anna_ai") {
      return {
        mode: "garrf_anna_ai",
        provider: "huggingface_qwen35_9b",
        model: "garrf-anna-9b",
        base_url: "",
        api_key: null,
        timeout_seconds: 120,
        max_tokens: 1200,
        temperature: 0.3,
        explicit_online_consent: false,
      };
    }
    const def = ONLINE_CATALOG[NG.onlineProvider] || { baseUrl: "" };
    return {
      mode: "online_api",
      provider: NG.onlineProvider || "gemini",
      model: (NG.onlineModel || "").trim(),
      base_url: (NG.onlineBaseUrl || def.baseUrl || "").trim(),
      api_key: NG.apiKey || null,
      timeout_seconds: 60,
      max_tokens: 1400,
      temperature: 0.35,
      explicit_online_consent: Boolean(NG.explicitConsent),
    };
  }

  function hasConfiguredAI() {
    if (NG.mode === "garrf_anna_ai") {
      return Boolean(NG.localStatus && NG.localStatus.ready);
    }
    return Boolean(NG.onlineProvider && NG.apiKey && NG.explicitConsent);
  }

  function populateModelSuggestions(provider, discoveredModels) {
    const dl = g("ngModelSuggestions");
    if (!dl) return;
    const list =
      Array.isArray(discoveredModels) && discoveredModels.length
        ? discoveredModels.map((m) => (typeof m === "string" ? m : m.id || m.name)).filter(Boolean)
        : (ONLINE_CATALOG[provider]?.suggestions || []);
    dl.innerHTML = list.map((m) => `<option value="${String(m).replace(/"/g, "&quot;")}"></option>`).join("");
  }

  function updateBadges() {
    const badge = g("aiModeBadge");
    if (!badge) return;
    badge.classList.remove("connected", "warn");
    if (NG.mode === "garrf_anna_ai") {
      const ready = NG.localStatus && NG.localStatus.ready;
      badge.textContent = ready ? "🧠 Anna GARRF AI (9B Ready)" : "🧠 Anna GARRF AI (Setup Required)";
      badge.classList.add(ready ? "connected" : "warn");
      badge.title = "Integrated Anna GARRF 9B local engine — click to configure AI settings";
    } else if (NG.connectionVerified && NG.onlineProvider && NG.apiKey && NG.explicitConsent) {
      badge.textContent = `✔ Online API: ${NG.onlineProvider}${NG.onlineModel ? " · " + NG.onlineModel : ""}`;
      badge.classList.add("connected");
      badge.title = "Verified Online API session — click to configure AI settings";
    } else if (NG.onlineProvider && NG.apiKey && NG.explicitConsent) {
      badge.textContent = `☁ Online API: ${NG.onlineProvider} (Not Tested)`;
      badge.classList.add("warn");
      badge.title = "Connection not tested yet — click to test connection";
    } else {
      badge.textContent = "⚙ Configure AI (Not Connected)";
      badge.title = "Click to configure Anna GARRF AI or Online API";
    }
  }

  function renderLocalStatusBox() {
    const box = g("ngLocalStatusBox");
    if (!box) return;
    if (!NG.localStatus) {
      box.textContent = "Checking local hardware and Anna GARRF 9B readiness…";
      return;
    }
    const s = NG.localStatus;
    if (s.ready) {
      box.innerHTML = `<span style="color:#10b981;font-weight:700">✔ Engine Ready · ${s.device_label}</span><br>Profile: <b>Anna GARRF 9B</b>`;
    } else {
      const issues = (s.issues || []).join(" ");
      box.innerHTML = `<span style="color:#f59e0b;font-weight:700">⚠ Setup Required</span> · Hardware: ${s.device_label}<br><span style="color:#cbd5e1">${issues}</span><br><span style="color:#94a3b8">Use <b>Online API</b> mode on limited hardware, or prepare the local engine on an institutional machine.</span>`;
    }
  }

  async function refreshLocalStatus() {
    if (NG.backendStatus === "direct_file") {
      NG.localStatus = null;
      const box = g("ngLocalStatusBox");
      if (box) {
        box.innerHTML = `<span style="color:#f59e0b;font-weight:700">⚠ Direct HTML Access Detected</span><br><span style="color:#cbd5e1">Basic PDF Reading works offline in this file. For Anna GARRF 9B or AI Teaching, launch the local server or visit <a href="${NG.hostedAppUrl}" target="_blank" rel="noopener" style="color:#93c5fd">${NG.hostedAppUrl}</a>.</span>`;
      }
      updateBadges();
      return;
    }
    try {
      const targetUrl =
        NG.deploymentInfo && NG.deploymentInfo.cloud_hosted
          ? `${NG.localCompanionUrl.replace(/\/+$/, "")}/api/garrf-anna/status`
          : apiUrl("/api/garrf-anna/status");
      const res = await fetch(targetUrl);
      if (res.ok) {
        NG.localStatus = await res.json();
        renderLocalStatusBox();
        updateBadges();
      }
    } catch {
      if (NG.deploymentInfo && NG.deploymentInfo.cloud_hosted) {
        const box = g("ngLocalStatusBox");
        if (box) {
          box.innerHTML = `<span style="color:#f59e0b;font-weight:700">⚠ Local Engine Companion Not Reachable</span><br><span style="color:#cbd5e1">On hosted mode, Anna GARRF 9B requires the institutional local inference engine running at <code>${NG.localCompanionUrl}</code>, or switch to <b>Online API</b>.</span>`;
        }
      }
    }
  }

  function syncDialogFromState() {
    const modeSel = g("ngModeSelect");
    if (!modeSel) return;
    modeSel.value = NG.mode;
    g("ngOnlinePanel").style.display = NG.mode === "online_api" ? "block" : "none";
    g("ngLocalPanel").style.display = NG.mode === "garrf_anna_ai" ? "block" : "none";

    g("ngOnlineProvider").value = NG.onlineProvider;
    g("ngOnlineModel").value = NG.onlineModel;
    g("ngOnlineBaseUrl").value = NG.onlineBaseUrl;
    g("ngOnlineKey").value = NG.apiKey;
    g("ngOnlineConsent").checked = NG.explicitConsent;
    const def = ONLINE_CATALOG[NG.onlineProvider];
    g("ngOnlineBaseWrap").style.display = def && def.needsBase ? "block" : "none";
    populateModelSuggestions(NG.onlineProvider);
  }

  function readDialogToState() {
    NG.mode = g("ngModeSelect").value;
    NG.onlineProvider = g("ngOnlineProvider").value;
    NG.onlineModel = g("ngOnlineModel").value.trim();
    NG.onlineBaseUrl = g("ngOnlineBaseUrl").value.trim();
    NG.apiKey = g("ngOnlineKey").value.trim();
    NG.explicitConsent = Boolean(g("ngOnlineConsent").checked);
    updateBadges();
  }

  async function testConnection() {
    readDialogToState();
    const out = g("ngTestStatus");
    if (NG.mode === "online_api") {
      if (!NG.onlineProvider) {
        out.textContent = "Select an AI provider first.";
        out.style.color = "#f59e0b";
        return;
      }
      if (!NG.apiKey) {
        out.textContent = "Enter your API key first.";
        out.style.color = "#f59e0b";
        return;
      }
      if (!NG.explicitConsent) {
        out.textContent = "Confirm the external processing consent checkbox first.";
        out.style.color = "#f59e0b";
        return;
      }
    }
    out.textContent = "Testing connection…";
    out.style.color = "#93c5fd";
    try {
      const res = await apiFetch("/api/providers/test", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(buildProviderConfig()),
      });
      const data = await res.json();
      if (!res.ok) {
        out.textContent = "✖ " + (data.detail || "Connection failed");
        out.style.color = "#ef4444";
        NG.connectionVerified = false;
        updateBadges();
        return;
      }
      NG.connectionVerified = Boolean(data.ok);
      if (data.ok && Array.isArray(data.models) && data.models.length) {
        populateModelSuggestions(NG.onlineProvider, data.models);
      }
      out.textContent = (data.ok ? "✔ " : "⚠ ") + data.message;
      out.style.color = data.ok ? "#10b981" : "#f59e0b";
      updateBadges();
    } catch (err) {
      NG.connectionVerified = false;
      out.textContent = "✖ Backend error: " + err.message;
      out.style.color = "#ef4444";
      updateBadges();
    }
  }

  function wireSettingsDialog() {
    const badge = g("aiModeBadge");
    if (badge) {
      badge.style.cursor = "pointer";
      badge.onclick = () => {
        syncDialogFromState();
        refreshLocalStatus();
        g("dlg").showModal();
      };
    }

    const cfgBtn = g("cfgBtn");
    if (cfgBtn) {
      cfgBtn.textContent = "⚙ AI & Picture Setup";
      cfgBtn.addEventListener("click", () => {
        syncDialogFromState();
        refreshLocalStatus();
      });
    }

    const modeSel = g("ngModeSelect");
    if (modeSel) {
      modeSel.addEventListener("change", () => {
        NG.mode = modeSel.value;
        syncDialogFromState();
        updateBadges();
      });
    }

    const provSel = g("ngOnlineProvider");
    if (provSel) {
      provSel.addEventListener("change", () => {
        NG.onlineProvider = provSel.value;
        NG.connectionVerified = false;
        const def = ONLINE_CATALOG[NG.onlineProvider] || { baseUrl: "" };
        NG.onlineModel = "";
        NG.onlineBaseUrl = def.baseUrl || "";
        const ts = g("ngTestStatus");
        if (ts) {
          ts.textContent = NG.onlineProvider ? "Connection not tested." : "Select an AI provider.";
          ts.style.color = "#94a3b8";
        }
        syncDialogFromState();
      });
    }

    const testBtn = g("ngTestBtn");
    if (testBtn) testBtn.addEventListener("click", testConnection);

    const saveBtn = g("ngSaveAiBtn");
    if (saveBtn) {
      saveBtn.addEventListener("click", () => {
        readDialogToState();
        if (typeof window.toast === "function") {
          window.toast("AI mode updated: " + (NG.mode === "garrf_anna_ai" ? "Anna GARRF AI" : "Online API"));
        }
        g("dlg").close();
      });
    }

    syncDialogFromState();
    updateBadges();
    refreshLocalStatus();
  }

  function enableLessonButtons(enabled) {
    ["ngStartTeachingBtn", "ngExportPptxBtn", "ngExportPptxDlgBtn", "btnUG", "btnPG", "btnExport", "qGo", "bMic"].forEach((id) => {
      const btn = g(id);
      if (btn) btn.disabled = !enabled;
    });
  }

  async function syncFileToBackend(file) {
    if (!file) return null;
    const ext = (file.name.split(".").pop() || "").toLowerCase();
    if (!["pdf", "pptx", "docx", "txt"].includes(ext)) return null;
    NG.uploadedFiles.set(file.name, file);
    NG.activeFilename = file.name;

    const badge = g("ngRagStatus");
    if (badge) {
      badge.textContent = `Processing ${file.name}…`;
      badge.style.color = "#93c5fd";
    }
    const fd = new FormData();
    fd.append("file", file);
    fd.append("session_id", SESSION_ID);
    try {
      const res = await apiFetch("/api/documents/upload", { method: "POST", body: fd });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        if (badge) {
          if (res.status >= 500) {
            badge.textContent = `AI backend unavailable (HTTP ${res.status}) — 📖 Read PDF works offline`;
            badge.style.color = "#f59e0b";
          } else {
            badge.textContent = `Upload error: ${err.detail || file.name}`;
            badge.style.color = "#ef4444";
          }
        }
        return null;
      }
      const data = await res.json();
      if (data && data.document) {
        const targetKey = currentApiTargetKey();
        if (!NG.syncedDocsByTarget.has(targetKey)) NG.syncedDocsByTarget.set(targetKey, new Set());
        NG.syncedDocsByTarget.get(targetKey).add(file.name);
        NG.uploadedDocs.set(file.name, {
          doc_id: data.document.doc_id,
          file_type: data.document.file_type,
          title: data.document.title,
        });
        NG.activeDocId = data.document.doc_id;
        NG.activeLesson = null;
        if (window.AnnaTeachingController) {
          window.AnnaTeachingController.lesson = null;
          window.AnnaTeachingController.preparedSlides = [];
        }
        if (badge) {
          badge.textContent = `${data.document.filename} (${data.document.total_pages} ${ext === "pptx" ? "slides" : "pages"}, ${data.chunk_count} chunks)`;
          badge.style.color = "#10b981";
        }
        enableLessonButtons(true);
        return data.document;
      }
    } catch (err) {
      if (badge) {
        badge.textContent =
          NG.backendStatus === "direct_file"
            ? "Browser PDF Reader Ready (AI backend requires hosted/local server)"
            : `AI backend unavailable — Basic PDF Reader (📖 Read PDF) still works offline`;
        badge.style.color = "#f59e0b";
      }
    }
    return null;
  }

  function hookFileUploads() {
    ["file", "presentationFiles"].forEach((id) => {
      const el = g(id);
      if (!el) return;
      el.addEventListener(
        "change",
        (e) => {
          const files = [...(e.target.files || [])];
          files.forEach((f) => syncFileToBackend(f));
        },
        true
      );
    });
  }

  async function ensureActiveDocOnCurrentTarget() {
    if (!NG.activeFilename) return;
    const targetKey = currentApiTargetKey();
    const synced = NG.syncedDocsByTarget.get(targetKey);
    if (synced && synced.has(NG.activeFilename)) return;
    const file = NG.uploadedFiles.get(NG.activeFilename);
    if (!file) return;
    const doc = await syncFileToBackend(file);
    if (!doc && useLocalCompanion()) {
      throw new Error(
        `Local Anna GARRF 9B engine is not reachable at ${NG.localCompanionUrl}. Start it locally or switch to Online API.`
      );
    }
  }

  async function generateLessonIfNeeded(options = {}) {
    await ensureActiveDocOnCurrentTarget();
    if (!NG.activeDocId) {
      throw new Error("Please upload a PDF, PPTX, or DOCX document first.");
    }
    if (NG.activeLesson && NG.activeLesson.source_doc_id === NG.activeDocId && !options.force) {
      return NG.activeLesson;
    }

    const themeSel = g("ngPptxThemeSel");
    const theme = options.theme || (themeSel ? themeSel.value : NG.selectedTheme) || "garrf_institutional";
    NG.selectedTheme = theme;

    const statusBadge = g("ngRagStatus");
    if (statusBadge) statusBadge.textContent = "Generating structured AI lesson plan…";

    const cfg = hasConfiguredAI() ? buildProviderConfig() : null;
    const res = await apiFetch("/api/lessons/generate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        session_id: SESSION_ID,
        doc_id: NG.activeDocId,
        audience_level: options.level || "ug",
        teaching_style: options.style || "indian",
        teaching_depth: options.depth || "standard",
        duration_minutes: options.duration || 20,
        theme,
        config: cfg,
        allow_deterministic_fallback: true,
      }),
    });
    if (!res.ok) {
      const errData = await res.json().catch(() => ({}));
      throw new Error(errData.detail || "Lesson generation failed");
    }
    const lesson = await res.json();
    NG.activeLesson = lesson;
    if (statusBadge) {
      statusBadge.textContent = `Lesson Ready: ${lesson.slides.length} slides (${lesson.provider_used})`;
    }
    return lesson;
  }

  async function startIntelligentTeaching() {
    try {
      if (typeof window.stopSpeech === "function") window.stopSpeech();
      if (!NG.activeDocId) {
        if (typeof window.toast === "function") {
          window.toast(
            NG.backendStatus === "offline" || NG.backendStatus === "direct_file"
              ? "AI Teaching requires the hosted/local backend. Use 📖 Read PDF for offline reading."
              : "Please upload a PDF or PPTX first."
          );
        }
        return;
      }
      if (typeof window.primeSpeech === "function") window.primeSpeech();
      const lesson = await generateLessonIfNeeded();
      if (window.AnnaTeachingController) {
        await window.AnnaTeachingController.loadLesson(lesson, SESSION_ID);
        window.AnnaTeachingController.openClassroomAndStart(true);
      }
    } catch (err) {
      if (typeof window.toast === "function") window.toast("AI Teaching error: " + err.message, 4500);
    }
  }

  async function downloadEditablePptx(themeOverride) {
    try {
      if (!NG.activeDocId) {
        if (typeof window.toast === "function") window.toast("Please upload a PDF/DOCX/PPTX document first.");
        return;
      }
      const theme = themeOverride || g("ngPptxThemeSel")?.value || NG.selectedTheme || "garrf_institutional";
      const lesson = await generateLessonIfNeeded({ theme });
      const res = await apiFetch("/api/export/pptx", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          session_id: SESSION_ID,
          lesson_id: lesson.lesson_id,
          theme,
        }),
      });
      if (!res.ok) {
        const ed = await res.json().catch(() => ({}));
        throw new Error(ed.detail || "PPTX export failed");
      }
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      const safeName = (lesson.lesson_title || "Anna_GARRF_Lesson").replace(/[^a-zA-Z0-9_-]+/g, "_");
      a.download = `${safeName}.pptx`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      if (typeof window.toast === "function") {
        window.toast("✔ Editable PowerPoint (.pptx) downloaded!");
      }
    } catch (err) {
      if (typeof window.toast === "function") window.toast("PPTX export error: " + err.message, 4500);
    }
  }

  function wireClassroomAndExportButtons() {
    const startBtn = g("ngStartTeachingBtn");
    if (startBtn) startBtn.addEventListener("click", startIntelligentTeaching);

    const hdrPptxBtn = g("ngExportPptxBtn");
    if (hdrPptxBtn) hdrPptxBtn.addEventListener("click", () => downloadEditablePptx());

    const dlgPptxBtn = g("ngExportPptxDlgBtn");
    if (dlgPptxBtn) dlgPptxBtn.addEventListener("click", () => downloadEditablePptx());

    const classPptxBtn = g("ocExportPptxBtn");
    if (classPptxBtn) {
      classPptxBtn.addEventListener("click", () => {
        const drop = g("ocToolsDrop");
        if (drop) drop.classList.remove("on");
        downloadEditablePptx();
      });
    }

    // Intercept classroom playback buttons when AnnaTeachingController manages an active LessonPlan
    const ctrl = () => window.AnnaTeachingController;

    const ocStart = g("ocStart");
    if (ocStart) {
      ocStart.addEventListener(
        "click",
        (e) => {
          if (ctrl() && ctrl().hasActiveLesson()) {
            e.stopImmediatePropagation();
            ctrl().playFrom(ctrl().slideIdx, 0);
          }
        },
        true
      );
    }

    const ocNext = g("ocNext");
    if (ocNext) {
      ocNext.addEventListener(
        "click",
        (e) => {
          if (ctrl() && ctrl().hasActiveLesson()) {
            e.stopImmediatePropagation();
            ctrl().nextSlide();
          }
        },
        true
      );
    }

    const ocPrev = g("ocPrev");
    if (ocPrev) {
      ocPrev.addEventListener(
        "click",
        (e) => {
          if (ctrl() && ctrl().hasActiveLesson()) {
            e.stopImmediatePropagation();
            ctrl().prevSlide();
          }
        },
        true
      );
    }

    const ocPause = g("ocPause");
    if (ocPause) {
      ocPause.addEventListener(
        "click",
        (e) => {
          if (ctrl() && ctrl().hasActiveLesson()) {
            e.stopImmediatePropagation();
            if (ctrl().state === "paused") {
              ocPause.textContent = "⏸ Pause";
              ctrl().resume();
            } else {
              ocPause.textContent = "▶ Resume";
              ctrl().pause();
            }
          }
        },
        true
      );
    }

    const ocContinueBtn = g("ocContinueBtn");
    if (ocContinueBtn) {
      ocContinueBtn.addEventListener(
        "click",
        (e) => {
          if (ctrl() && ctrl().hasActiveLesson()) {
            e.stopImmediatePropagation();
            ctrl().nextSlide();
          }
        },
        true
      );
    }

    const ocExit = g("ocExit");
    if (ocExit) {
      ocExit.addEventListener(
        "click",
        () => {
          if (ctrl()) ctrl().cancelAllAudio();
          if (window.PointerEngine) window.PointerEngine.clearHighlight();
        },
        true
      );
    }

    const ocQGo = g("ocQGo");
    if (ocQGo) {
      ocQGo.addEventListener(
        "click",
        (e) => {
          if (ctrl() && ctrl().hasActiveLesson()) {
            const q = (g("ocQ")?.value || "").trim();
            if (q) {
              e.stopImmediatePropagation();
              g("ocQ").value = "";
              ctrl().interruptForQuestion(q);
            }
          }
        },
        true
      );
    }

    const ocQ = g("ocQ");
    if (ocQ) {
      ocQ.addEventListener(
        "keydown",
        (e) => {
          if (e.key === "Enter" && ctrl() && ctrl().hasActiveLesson()) {
            const q = ocQ.value.trim();
            if (q) {
              e.preventDefault();
              e.stopImmediatePropagation();
              ocQ.value = "";
              ctrl().interruptForQuestion(q);
            }
          }
        },
        true
      );
    }

    const ocQAResume = g("ocQAResume");
    if (ocQAResume) {
      ocQAResume.addEventListener(
        "click",
        (e) => {
          if (ctrl() && ctrl().hasActiveLesson()) {
            e.stopImmediatePropagation();
            ctrl().resumeAfterQuestion();
          }
        },
        true
      );
    }
  }

  function installBackendHooks() {
    window.activeAiLabel = () => {
      if (NG.mode === "garrf_anna_ai") {
        const ready = NG.localStatus && NG.localStatus.ready;
        return ready ? "🧠 Anna GARRF AI (9B Ready)" : "🧠 Anna GARRF AI (Setup Required)";
      }
      if (NG.connectionVerified && NG.onlineProvider && NG.apiKey && NG.explicitConsent) {
        return `✔ Online API: ${NG.onlineProvider}${NG.onlineModel ? " · " + NG.onlineModel : ""}`;
      }
      if (NG.onlineProvider && NG.apiKey && NG.explicitConsent) {
        return `☁ Online API: ${NG.onlineProvider} (Not Tested)`;
      }
      return "⚙ Configure AI (Not Connected)";
    };

    const origResetUI = window.resetUI;
    if (typeof origResetUI === "function") {
      window.resetUI = () => {
        NG.activeDocId = null;
        NG.activeLesson = null;
        if (window.LIB && window.LIB.length === 0) {
          NG.uploadedDocs.clear();
        }
        if (window.AnnaTeachingController) {
          window.AnnaTeachingController.cancelAllAudio();
          window.AnnaTeachingController.lesson = null;
          window.AnnaTeachingController.preparedSlides = [];
        }
        origResetUI();
      };
    }

    window.callBestAI = async (payload) => {
      const cfg = buildProviderConfig();
      const hasOnlineReady = cfg.mode === "online_api" && Boolean(cfg.api_key) && cfg.explicit_online_consent;
      const hasLocalReady = cfg.mode === "garrf_anna_ai" && NG.localStatus && NG.localStatus.ready;

      if (cfg.mode === "garrf_anna_ai" && !hasLocalReady) return null;
      if (cfg.mode === "online_api" && !hasOnlineReady) return null;

      try {
        if (payload && payload.mode === "qa" && payload.question && NG.uploadedDocs.size > 0) {
          await ensureActiveDocOnCurrentTarget();
          const curSlideNum =
            window.OC && Array.isArray(window.OC.slides) && window.OC.slides[window.OC.idx]
              ? window.OC.slides[window.OC.idx].page || window.OC.idx + 1
              : (window.S && window.S.page) || null;
          const qaRes = await apiFetch("/api/qa/ask", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              session_id: SESSION_ID,
              question: payload.question,
              active_doc_id: null,
              current_page_or_slide: curSlideNum,
              current_slide_title: payload.slideTitle || null,
              level: payload.level === "pg" ? "pg" : "ug",
              teaching_style: payload.indianStyle === false ? "international" : "indian",
              top_k: 6,
              config: cfg,
              allow_extractive_fallback: true,
            }),
          });
          if (qaRes.ok) {
            const qd = await qaRes.json();
            let ans = qd.answer || "";
            if (qd.citations && qd.citations.length) {
              const citeSummary = qd.citations
                .slice(0, 3)
                .map((c) => `[${c.doc_title} • p./Slide ${c.page_or_slide}]`)
                .join("  ");
              ans += `\n\nSources: ${citeSummary}`;
            }
            return { text: ans, provider: qd.provider_used };
          }
        }

        const sysPrompt =
          "You are Anna GARRF AI (Prof. Anna) at GARRF. " +
          (payload.indianStyle !== false
            ? "Teach like a warm, crystal-clear Indian engineering professor using intuition before formalism, never copying textbook prose verbatim."
            : "Teach like a clear international university lecturer.") +
          ` Level: ${payload.level === "pg" ? "Postgraduate" : "Undergraduate"}.`;

        const userPrompt =
          `Task: ${payload.taskDescription || "Explain clearly"}\n` +
          `Topic: ${payload.slideTitle || "Lesson"}\n\n` +
          `Source Context:\n${payload.context || ""}\n` +
          (payload.question ? `\nStudent Question: ${payload.question}` : "");

        const firstImg = payload.images && payload.images.length ? payload.images[0] : null;
        const msg = { role: "user", content: userPrompt };
        if (firstImg && typeof firstImg === "string" && firstImg.includes(",")) {
          const mime = (firstImg.match(/^data:([^;]+);base64,/) || [])[1] || "image/png";
          msg.image_base64 = firstImg.split(",")[1];
          msg.image_mime_type = mime;
        }

        const chatTarget = apiUrl("/api/chat");
        const chatRes = await fetch(chatTarget, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            config: cfg,
            messages: [{ role: "system", content: sysPrompt }, msg],
          }),
        });
        if (chatRes.ok) {
          const cd = await chatRes.json();
          if (cd.content && cd.content.trim()) {
            return { text: cd.content.trim(), provider: `${cd.provider}:${cd.model}` };
          }
        }
      } catch (err) {
        console.warn("Anna GARRF AI backend call error:", err);
      }
      return null;
    };
  }

  window.AnnaNextGenBridge = {
    getSessionId: () => SESSION_ID,
    getState: () => NG,
    apiUrl,
    apiFetch,
    generateLessonIfNeeded,
    startIntelligentTeaching,
    downloadEditablePptx,
  };

  window.addEventListener("DOMContentLoaded", async () => {
    await loadDeploymentConfig();
    wireSettingsDialog();
    hookFileUploads();
    wireClassroomAndExportButtons();
    installBackendHooks();
  });
})();
