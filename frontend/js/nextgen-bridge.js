/* Anna GARRF AI NextGen Bridge — Two-Mode AI, Verified Connection Guard, Guided Prep, Async Jobs & Classroom Orchestration */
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
    uploadedDocs: new Map(), // filename -> { doc_id, file_type, title, total_pages, checksum }
    activeDocId: null,
    activeDocMeta: null,
    activeLesson: null,
    selectedTheme: "garrf_institutional",
    activeJobId: null,
    isPreparing: false,
  };

  const g = (id) => document.getElementById(id);

  function escHtml(s) {
    return String(s ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function apiUrl(path) {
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
        max_tokens: 1400,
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
      max_tokens: 1600,
      temperature: 0.35,
      explicit_online_consent: Boolean(NG.explicitConsent),
    };
  }

  // Strictly requires verified readiness — entering an API key alone is NOT proof of connection!
  function hasConfiguredAI() {
    if (NG.mode === "garrf_anna_ai") {
      return Boolean(NG.localStatus && NG.localStatus.ready);
    }
    return Boolean(NG.connectionVerified && NG.onlineProvider && NG.apiKey && NG.explicitConsent);
  }

  function updateArtifactBar(lessonOverride = null) {
    const bar = g("ngArtifactBar");
    const badge = g("ngArtifactBadge");
    if (!bar || !badge) return;
    const lesson = lessonOverride || NG.activeLesson;
    const hasDoc = Boolean(NG.activeDocMeta || (window.S && window.S.doc));
    if (!hasDoc && !lesson) {
      bar.classList.remove("on");
      return;
    }
    bar.classList.add("on");
    badge.className = "ng-art-pill";
    if (lesson) {
      if (lesson.workflow === "pptx_teaching") {
        badge.classList.add("orig");
        badge.textContent = `Original PPTX · ${lesson.slides.length} slides (Preserved)`;
      } else if (lesson.generation_mode === "ai_generated") {
        badge.classList.add("gen");
        badge.textContent = `Generated Presentation · ${lesson.slides.length} slides (from ${lesson.total_pages_or_slides || "?"}p ${String(lesson.source_file_type || "PDF").toUpperCase()})`;
      } else {
        badge.classList.add("draft");
        badge.textContent = `Structured Draft · ${lesson.slides.length} slides (Connect AI for full synthesis)`;
      }
    } else if (NG.activeDocMeta) {
      const ft = String(NG.activeDocMeta.file_type || "pdf").toUpperCase();
      badge.classList.add("orig");
      badge.textContent = `Original ${ft} · ${NG.activeDocMeta.total_pages} ${ft === "PPTX" ? "slides" : "pages"}`;
    } else if (window.S && window.S.doc) {
      badge.classList.add("orig");
      badge.textContent = `Original Document (Browser Reader)`;
    }
  }
  window.updateArtifactBar = updateArtifactBar;

  function showPrepProgress(visible, message = "", pct = null) {
    const wrap = g("ngPrepProgress");
    const msgEl = g("ngPrepMsg");
    const fillEl = g("ngPrepBarFill");
    const pctEl = g("ngPrepPct");
    if (!wrap) return;
    if (!visible) {
      wrap.classList.remove("on");
      return;
    }
    wrap.classList.add("on");
    if (msgEl) msgEl.textContent = message || "Preparing lecture…";
    if (fillEl) {
      if (typeof pct === "number" && pct >= 0 && pct <= 100) {
        fillEl.classList.remove("indet");
        fillEl.style.width = `${Math.round(pct)}%`;
        if (pctEl) pctEl.textContent = `${Math.round(pct)}%`;
      } else {
        fillEl.classList.add("indet");
        fillEl.style.width = "";
        if (pctEl) pctEl.textContent = "";
      }
    }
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
      badge.title = "Integrated Anna GARRF 9B local engine — click to configure";
    } else if (NG.connectionVerified && NG.onlineProvider && NG.apiKey && NG.explicitConsent) {
      badge.textContent = `✔ Online: ${NG.onlineProvider}${NG.onlineModel ? " · " + NG.onlineModel : ""}`;
      badge.classList.add("connected");
      badge.title = "Verified Online API session — click to configure";
    } else if (NG.onlineProvider && NG.apiKey && NG.explicitConsent) {
      badge.textContent = `⚠ Online: ${NG.onlineProvider} (Unverified)`;
      badge.classList.add("warn");
      badge.title = "Key entered, but connection is not verified yet — click Test Connection";
    } else {
      badge.textContent = "⚙ Configure AI";
      badge.title = "Reader works offline. Click to connect Anna GARRF AI or Online API.";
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
      box.innerHTML = `<span style="color:#6ee7b7;font-weight:700">✔ Engine Ready · ${escHtml(s.device_label)}</span><br>Profile: <b>Anna GARRF 9B</b>`;
    } else {
      const issues = (s.issues || []).join(" ");
      box.innerHTML = `<span style="color:#e0be6f;font-weight:700">⚠ Setup Required</span> · Hardware: ${escHtml(s.device_label)}<br><span style="color:#d6cfc0">${escHtml(issues)}</span><br><span style="color:#9c9689">Use <b>Online API</b> on limited hardware, or prepare the local engine on an institutional machine.</span>`;
    }
  }

  async function refreshLocalStatus() {
    if (NG.backendStatus === "direct_file") {
      NG.localStatus = null;
      const box = g("ngLocalStatusBox");
      if (box) {
        box.innerHTML = `<span style="color:#e0be6f;font-weight:700">⚠ Direct HTML Access Detected</span><br><span style="color:#d6cfc0">Basic PDF Reading works offline. For Anna GARRF 9B or AI Teaching, launch the local server or visit <a href="${escHtml(NG.hostedAppUrl)}" target="_blank" rel="noopener" style="color:#e0be6f">${escHtml(NG.hostedAppUrl)}</a>.</span>`;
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
          box.innerHTML = `<span style="color:#e0be6f;font-weight:700">⚠ Local Engine Companion Not Reachable</span><br><span style="color:#d6cfc0">On hosted mode, Anna GARRF 9B requires the institutional local inference engine running at <code>${escHtml(NG.localCompanionUrl)}</code>, or switch to <b>Online API</b>.</span>`;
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
        out.style.color = "#e0be6f";
        return;
      }
      if (!NG.apiKey) {
        out.textContent = "Enter your API key first.";
        out.style.color = "#e0be6f";
        return;
      }
      if (!NG.explicitConsent) {
        out.textContent = "Confirm the external processing consent checkbox first.";
        out.style.color = "#e0be6f";
        return;
      }
    }
    out.textContent = "Testing connection…";
    out.style.color = "#e0be6f";
    try {
      const res = await apiFetch("/api/providers/test", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(buildProviderConfig()),
      });
      const data = await res.json();
      if (!res.ok) {
        out.textContent = "✖ " + (data.detail || "Connection failed");
        out.style.color = "#f87171";
        NG.connectionVerified = false;
        updateBadges();
        return;
      }
      NG.connectionVerified = Boolean(data.ok);
      if (data.ok && Array.isArray(data.models) && data.models.length) {
        populateModelSuggestions(NG.onlineProvider, data.models);
      }
      out.textContent = (data.ok ? "✔ " : "⚠ ") + data.message;
      out.style.color = data.ok ? "#6ee7b7" : "#e0be6f";
      updateBadges();
    } catch (err) {
      NG.connectionVerified = false;
      out.textContent = "✖ Backend error: " + err.message;
      out.style.color = "#f87171";
      updateBadges();
    }
  }

  function wireHeaderMoreMenu() {
    const btn = g("hdrMoreBtn");
    const drop = g("hdrMoreDrop");
    if (!btn || !drop) return;
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      drop.classList.toggle("on");
    });
    document.addEventListener("click", (e) => {
      if (!e.target.closest(".hdr-more-wrap")) drop.classList.remove("on");
    });
    drop.querySelectorAll("button").forEach((b) => {
      b.addEventListener("click", () => drop.classList.remove("on"));
    });
  }

  function wireSettingsDialog() {
    const badge = g("aiModeBadge");
    if (badge) {
      badge.onclick = () => {
        syncDialogFromState();
        refreshLocalStatus();
        g("dlg").showModal();
      };
    }

    const cfgBtn = g("cfgBtn");
    if (cfgBtn) {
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
          ts.style.color = "#9c9689";
        }
        syncDialogFromState();
      });
    }

    // Editing key, model, or base URL invalidates prior verification!
    ["ngOnlineKey", "ngOnlineModel", "ngOnlineBaseUrl", "ngOnlineConsent"].forEach((id) => {
      const el = g(id);
      if (el) {
        el.addEventListener("input", () => {
          NG.connectionVerified = false;
          updateBadges();
        });
        el.addEventListener("change", () => {
          NG.connectionVerified = false;
          updateBadges();
        });
      }
    });

    const testBtn = g("ngTestBtn");
    if (testBtn) testBtn.addEventListener("click", testConnection);

    const saveBtn = g("ngSaveAiBtn");
    if (saveBtn) {
      saveBtn.addEventListener("click", () => {
        readDialogToState();
        if (typeof window.toast === "function") {
          window.toast(
            NG.mode === "garrf_anna_ai"
              ? "AI mode set to Anna GARRF AI (local 9B engine)."
              : NG.connectionVerified
                ? `Verified Online API ready: ${NG.onlineProvider}`
                : "Saved Online API settings. Click Test Connection to verify readiness."
          );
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

    const badge = g("ngRagStatus");
    if (badge) {
      badge.textContent = `Indexing ${file.name}…`;
      badge.style.color = "#e0be6f";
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
            badge.textContent = `Backend unavailable (HTTP ${res.status}) — 📖 Read PDF works offline`;
            badge.style.color = "#e0be6f";
          } else {
            badge.textContent = `Upload error: ${err.detail || file.name}`;
            badge.style.color = "#f87171";
          }
        }
        return null;
      }
      const data = await res.json();
      if (data && data.document) {
        const meta = {
          doc_id: data.document.doc_id,
          file_type: data.document.file_type,
          title: data.document.title,
          filename: data.document.filename,
          total_pages: data.document.total_pages,
          checksum: data.document.content_checksum || "",
        };
        NG.uploadedDocs.set(file.name, meta);
        NG.activeDocId = meta.doc_id;
        NG.activeDocMeta = meta;
        NG.activeLesson = null;
        if (window.AnnaTeachingController) {
          window.AnnaTeachingController.lesson = null;
          window.AnnaTeachingController.preparedSlides = [];
        }
        if (badge) {
          badge.textContent = `${data.chunk_count} searchable chunks ready`;
          badge.style.color = "#6ee7b7";
        }
        enableLessonButtons(true);
        updateArtifactBar(null);
        return data.document;
      }
    } catch {
      if (badge) {
        badge.textContent =
          NG.backendStatus === "direct_file"
            ? "Browser PDF Reader Ready (AI backend requires local/hosted server)"
            : `Backend unavailable — Basic PDF Reader works offline`;
        badge.style.color = "#e0be6f";
      }
      updateArtifactBar(null);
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

  function readPrepFormOptions() {
    const rawCount = Number(g("ngPrepSlideCount")?.value || 0);
    return {
      lecture_title: (g("ngPrepTitle")?.value || "").trim() || null,
      audience_level: g("ngPrepLevel")?.value || "ug",
      teaching_style: g("ngPrepStyle")?.value || "indian",
      teaching_depth: g("ngPrepDepth")?.value || "standard",
      theme: g("ngPrepTheme")?.value || NG.selectedTheme || "garrf_institutional",
      target_slide_count: rawCount >= 3 && rawCount <= 24 ? rawCount : null,
      examples_focus: Boolean(g("ngPrepExamples")?.checked ?? true),
      diagram_focus: Boolean(g("ngPrepDiagrams")?.checked ?? true),
      exam_focus: Boolean(g("ngPrepExam")?.checked ?? false),
      custom_instructions: (g("ngCustomInstructions")?.value || "").trim(),
      redesign_pptx: Boolean(g("ngPrepRedesignPptx")?.checked ?? false),
    };
  }

  function openGuidedPrepDialog() {
    if (!NG.activeDocId) {
      if (typeof window.toast === "function") {
        window.toast(
          NG.backendStatus === "offline" || NG.backendStatus === "direct_file"
            ? "AI Teaching requires the hosted/local backend. Use 📖 Read PDF for offline reading."
            : "Please upload a PDF, PPTX, or DOCX document first."
        );
      }
      return;
    }
    const dlg = g("ngPrepDlg");
    if (!dlg) {
      startIntelligentTeaching();
      return;
    }
    const meta = NG.activeDocMeta || { title: window.S?.doc?.title || "Document", filename: "", file_type: "pdf", total_pages: 1 };
    const isPptx = String(meta.file_type).toLowerCase() === "pptx";
    g("ngPrepDocSummary").innerHTML =
      `<b>Source Material:</b> ${escHtml(meta.filename || meta.title)} · ` +
      `<span class="ng-art-pill orig">${escHtml(String(meta.file_type || "PDF").toUpperCase())} (${meta.total_pages} ${isPptx ? "slides" : "pages"})</span>`;
    if (g("ngPrepTitle")) g("ngPrepTitle").value = meta.title || "";
    if (g("ngPrepPptxNote")) g("ngPrepPptxNote").style.display = isPptx ? "block" : "none";
    if (g("ngPrepRedesignPptx")) g("ngPrepRedesignPptx").checked = false;
    if (g("ngOutlineWrap")) g("ngOutlineWrap").style.display = "none";

    const hint = g("ngPrepAiHint");
    if (hint) {
      if (hasConfiguredAI()) {
        hint.style.color = "#6ee7b7";
        hint.textContent = "✔ Verified AI connected — genuine conceptual presentation & professor narration will be generated.";
      } else {
        hint.style.color = "#e0be6f";
        hint.textContent = "⚠ No verified AI connected — a structured draft will be prepared locally (connect AI in ⚙ Configure AI for full professor synthesis).";
      }
    }
    dlg.showModal();
  }

  async function previewOutlineInDialog() {
    if (!NG.activeDocId) return;
    const opts = readPrepFormOptions();
    const wrap = g("ngOutlineWrap");
    const list = g("ngOutlineList");
    if (!wrap || !list) return;
    wrap.style.display = "block";
    list.textContent = "Analyzing document concepts and proposing slide outline…";
    try {
      const cfg = hasConfiguredAI() ? buildProviderConfig() : null;
      const res = await apiFetch("/api/lessons/outline", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          session_id: SESSION_ID,
          doc_id: NG.activeDocId,
          ...opts,
          config: cfg,
          allow_deterministic_fallback: true,
        }),
      });
      if (!res.ok) throw new Error("Outline preview failed");
      const data = await res.json();
      const modeLabel =
        data.generation_mode === "preserved_pptx"
          ? "Preserved Original PPTX"
          : data.generation_mode === "ai_generated"
            ? "AI-Generated Outline"
            : "Structured Draft Outline (No AI connected)";
      const items = (data.slide_plan || [])
        .map((s, i) => `<div><b>${i + 1}.</b> ${escHtml(s.title)} <span style="color:#9c9689">[${escHtml(String(s.layout_type || "concept").replace(/_/g, " "))} · p.${escHtml((s.source_pages || [1]).join(","))}]</span></div>`)
        .join("");
      list.innerHTML = `<div style="color:#e0be6f;margin-bottom:6px"><b>${escHtml(modeLabel)}</b> · ${escHtml(data.lesson_title || "")}</div>${items}`;
    } catch (err) {
      list.textContent = "Could not preview outline: " + err.message;
    }
  }

  async function cancelActivePreparation() {
    if (NG.activeJobId) {
      const jid = NG.activeJobId;
      NG.activeJobId = null;
      try {
        await apiFetch(`/api/jobs/${encodeURIComponent(jid)}/cancel`, { method: "POST" });
      } catch {}
    }
    NG.isPreparing = false;
    showPrepProgress(false);
    if (typeof window.toast === "function") window.toast("Lecture preparation cancelled.");
  }

  async function generateLessonWithProgress(options = {}) {
    if (!NG.activeDocId) {
      throw new Error("Please upload a PDF, PPTX, or DOCX document first.");
    }
    if (NG.isPreparing) {
      if (typeof window.toast === "function") window.toast("A lecture preparation is already running — please wait or cancel it.");
      return null;
    }
    if (NG.activeLesson && NG.activeLesson.source_doc_id === NG.activeDocId && !options.force) {
      return NG.activeLesson;
    }

    const themeSel = g("ngPptxThemeSel");
    const theme = options.theme || (themeSel ? themeSel.value : NG.selectedTheme) || "garrf_institutional";
    NG.selectedTheme = theme;
    NG.isPreparing = true;

    const cfg = hasConfiguredAI() ? buildProviderConfig() : null;
    const payload = {
      session_id: SESSION_ID,
      doc_id: NG.activeDocId,
      lecture_title: options.lecture_title || null,
      audience_level: options.audience_level || options.level || "ug",
      teaching_style: options.teaching_style || options.style || "indian",
      teaching_depth: options.teaching_depth || options.depth || "standard",
      target_slide_count: options.target_slide_count || null,
      duration_minutes: options.duration || 20,
      theme,
      examples_focus: options.examples_focus !== undefined ? options.examples_focus : true,
      diagram_focus: options.diagram_focus !== undefined ? options.diagram_focus : true,
      exam_focus: Boolean(options.exam_focus),
      custom_instructions: options.custom_instructions || "",
      redesign_pptx: Boolean(options.redesign_pptx),
      config: cfg,
      allow_deterministic_fallback: true,
    };

    try {
      showPrepProgress(true, "Starting lecture preparation…", null);
      const launchRes = await apiFetch("/api/lessons/generate-async", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (!launchRes.ok) {
        const errData = await launchRes.json().catch(() => ({}));
        throw new Error(errData.detail || "Could not start lecture preparation");
      }
      const { job_id } = await launchRes.json();
      NG.activeJobId = job_id;

      // Poll non-blockingly so the UI stays fully interactive
      let finalLessonId = null;
      while (NG.activeJobId === job_id) {
        await new Promise((r) => setTimeout(r, 320));
        if (NG.activeJobId !== job_id) return null;
        const stRes = await apiFetch(`/api/jobs/${encodeURIComponent(job_id)}`);
        if (!stRes.ok) throw new Error("Lost contact with preparation job.");
        const st = await stRes.json();
        showPrepProgress(true, st.message || st.stage || "Preparing…", st.progress > 0 ? st.progress : null);
        if (st.status === "completed" && st.lesson_id) {
          finalLessonId = st.lesson_id;
          break;
        }
        if (st.status === "failed") {
          throw new Error(st.error || st.message || "Preparation failed");
        }
        if (st.status === "cancelled") {
          return null;
        }
      }

      if (!finalLessonId) return null;
      const lesRes = await apiFetch(`/api/lessons/${encodeURIComponent(SESSION_ID)}/${encodeURIComponent(finalLessonId)}`);
      if (!lesRes.ok) throw new Error("Prepared lecture could not be retrieved.");
      const lesson = await lesRes.json();
      NG.activeLesson = lesson;
      NG.activeJobId = null;
      showPrepProgress(false);
      updateArtifactBar(lesson);
      const statusBadge = g("ngRagStatus");
      if (statusBadge) {
        statusBadge.textContent = `Prepared: ${lesson.slides.length} slides`;
        statusBadge.style.color = "#6ee7b7";
      }
      return lesson;
    } catch (err) {
      showPrepProgress(false);
      NG.activeJobId = null;
      throw err;
    } finally {
      NG.isPreparing = false;
    }
  }

  async function startIntelligentTeaching(options = {}) {
    try {
      if (typeof window.stopSpeech === "function") window.stopSpeech();
      if (typeof window.primeSpeech === "function") window.primeSpeech();
      const lesson = await generateLessonWithProgress({ force: Boolean(options.force), ...options });
      if (!lesson) return;
      if (window.AnnaTeachingController) {
        await window.AnnaTeachingController.loadLesson(lesson, SESSION_ID);
        window.AnnaTeachingController.openClassroomAndStart(true);
      }
    } catch (err) {
      if (typeof window.toast === "function") window.toast("AI Teaching error: " + err.message, 5000);
    }
  }

  async function downloadEditablePptx(themeOverride) {
    try {
      if (!NG.activeDocId) {
        if (typeof window.toast === "function") window.toast("Please upload a PDF/DOCX/PPTX document first.");
        return;
      }
      const theme = themeOverride || g("ngPptxThemeSel")?.value || NG.selectedTheme || "garrf_institutional";
      const lesson = await generateLessonWithProgress({ theme });
      if (!lesson) return;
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
    g("ngStartTeachingBtn")?.addEventListener("click", openGuidedPrepDialog);
    g("ngPreviewOutlineBtn")?.addEventListener("click", previewOutlineInDialog);
    g("ngConfirmPrepBtn")?.addEventListener("click", () => {
      const opts = readPrepFormOptions();
      g("ngPrepDlg")?.close();
      startIntelligentTeaching({ ...opts, force: true });
    });
    g("ngPrepCancelBtn")?.addEventListener("click", cancelActivePreparation);

    g("ngExportPptxBtn")?.addEventListener("click", () => downloadEditablePptx());
    g("ngExportPptxDlgBtn")?.addEventListener("click", () => downloadEditablePptx());
    g("ocExportPptxBtn")?.addEventListener("click", () => {
      g("ocToolsDrop")?.classList.remove("on");
      downloadEditablePptx();
    });

    const ctrl = () => window.AnnaTeachingController;

    const ocStart = g("ocStart");
    if (ocStart) {
      ocStart.addEventListener("click", (e) => {
        if (ctrl() && ctrl().hasActiveLesson()) {
          e.stopImmediatePropagation();
          ctrl().playFrom(ctrl().slideIdx, 0);
        }
      }, true);
    }

    const ocNext = g("ocNext");
    if (ocNext) {
      ocNext.addEventListener("click", (e) => {
        if (ctrl() && ctrl().hasActiveLesson()) {
          e.stopImmediatePropagation();
          ctrl().nextSlide();
        }
      }, true);
    }

    const ocPrev = g("ocPrev");
    if (ocPrev) {
      ocPrev.addEventListener("click", (e) => {
        if (ctrl() && ctrl().hasActiveLesson()) {
          e.stopImmediatePropagation();
          ctrl().prevSlide();
        }
      }, true);
    }

    const ocContinueBtn = g("ocContinueBtn");
    if (ocContinueBtn) {
      ocContinueBtn.addEventListener("click", (e) => {
        if (ctrl() && ctrl().hasActiveLesson()) {
          e.stopImmediatePropagation();
          ctrl().nextSlide();
        }
      }, true);
    }

    const ocPause = g("ocPause");
    if (ocPause) {
      ocPause.addEventListener("click", (e) => {
        if (ctrl() && ctrl().hasActiveLesson()) {
          e.stopImmediatePropagation();
          if (ctrl().state === "paused" || ctrl().state === "stopped" || ctrl().state === "ready") {
            ctrl().resume();
          } else {
            ctrl().pause();
          }
        }
      }, true);
    }

    g("ocStopBtn")?.addEventListener("click", () => {
      if (ctrl() && ctrl().hasActiveLesson()) {
        ctrl().stop();
      } else if (typeof window.stopSpeech === "function") {
        window.stopSpeech();
      }
    });

    g("ocRepeatBtn")?.addEventListener("click", () => {
      if (ctrl() && ctrl().hasActiveLesson()) {
        ctrl().repeatSlide();
      } else if (typeof window.ocSpeak === "function") {
        window.ocSpeak();
      }
    });

    g("ocSlideSel")?.addEventListener("change", (e) => {
      const idx = Number(e.target.value);
      if (ctrl() && ctrl().hasActiveLesson()) {
        ctrl().goToSlide(idx);
      } else if (typeof window.ocGoTo === "function") {
        window.ocGoTo(idx);
      }
    });

    g("ocRevealAllBtn")?.addEventListener("click", () => {
      g("ocToolsDrop")?.classList.remove("on");
      if (ctrl()) ctrl().toggleRevealAll();
    });

    const ocExit = g("ocExit");
    if (ocExit) {
      ocExit.addEventListener("click", () => {
        if (ctrl()) {
          if (ctrl().hasActiveLesson()) ctrl()._persistCheckpoint(ctrl().state);
          ctrl().cancelAllAudio();
        }
        if (window.PointerEngine) window.PointerEngine.clearHighlight();
      }, true);
    }

    const ocQGo = g("ocQGo");
    if (ocQGo) {
      ocQGo.addEventListener("click", (e) => {
        if (ctrl() && ctrl().hasActiveLesson()) {
          const q = (g("ocQ")?.value || "").trim();
          if (q) {
            e.stopImmediatePropagation();
            g("ocQ").value = "";
            ctrl().interruptForQuestion(q);
          }
        }
      }, true);
    }

    const ocQ = g("ocQ");
    if (ocQ) {
      ocQ.addEventListener("keydown", (e) => {
        if (e.key === "Enter" && ctrl() && ctrl().hasActiveLesson()) {
          const q = ocQ.value.trim();
          if (q) {
            e.preventDefault();
            e.stopImmediatePropagation();
            ocQ.value = "";
            ctrl().interruptForQuestion(q);
          }
        }
      }, true);
    }

    const ocQAResume = g("ocQAResume");
    if (ocQAResume) {
      ocQAResume.addEventListener("click", (e) => {
        if (ctrl() && ctrl().hasActiveLesson()) {
          e.stopImmediatePropagation();
          ctrl().resumeAfterQuestion();
        }
      }, true);
    }
  }

  function installBackendHooks() {
    window.activeAiLabel = () => {
      if (NG.mode === "garrf_anna_ai") {
        const ready = NG.localStatus && NG.localStatus.ready;
        return ready ? "🧠 Anna GARRF AI (9B Ready)" : "🧠 Anna GARRF AI (Setup Required)";
      }
      if (NG.connectionVerified && NG.onlineProvider && NG.apiKey && NG.explicitConsent) {
        return `✔ Online: ${NG.onlineProvider}${NG.onlineModel ? " · " + NG.onlineModel : ""}`;
      }
      if (NG.onlineProvider && NG.apiKey && NG.explicitConsent) {
        return `⚠ Online: ${NG.onlineProvider} (Unverified)`;
      }
      return "⚙ Configure AI";
    };

    const origResetUI = window.resetUI;
    if (typeof origResetUI === "function") {
      window.resetUI = () => {
        NG.activeDocId = null;
        NG.activeDocMeta = null;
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
        updateArtifactBar(null);
      };
    }

    window.callBestAI = async (payload) => {
      const cfg = buildProviderConfig();
      const hasOnlineReady = cfg.mode === "online_api" && NG.connectionVerified && Boolean(cfg.api_key) && cfg.explicit_online_consent;
      const hasLocalReady = cfg.mode === "garrf_anna_ai" && NG.localStatus && NG.localStatus.ready;

      if (cfg.mode === "garrf_anna_ai" && !hasLocalReady) return null;
      if (cfg.mode === "online_api" && !hasOnlineReady) return null;

      try {
        if (payload && payload.mode === "qa" && payload.question && NG.uploadedDocs.size > 0) {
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
                .map((c) => `[${c.doc_title} · p./Slide ${c.page_or_slide}]`)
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

        const chatTarget =
          cfg.mode === "garrf_anna_ai" && NG.deploymentInfo && NG.deploymentInfo.cloud_hosted
            ? `${NG.localCompanionUrl.replace(/\/+$/, "")}/api/chat`
            : apiUrl("/api/chat");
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
    hasConfiguredAI,
    openGuidedPrepDialog,
    generateLessonIfNeeded: generateLessonWithProgress,
    startIntelligentTeaching,
    downloadEditablePptx,
  };

  window.addEventListener("DOMContentLoaded", async () => {
    await loadDeploymentConfig();
    wireHeaderMoreMenu();
    wireSettingsDialog();
    hookFileUploads();
    wireClassroomAndExportButtons();
    installBackendHooks();
  });
})();
