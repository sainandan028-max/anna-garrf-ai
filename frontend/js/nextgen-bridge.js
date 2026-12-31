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
    localProfile: "auto",
    localPref: "balanced",
    prepStrategy: "fully_prepared",
    activeJobId: null,
    prepCancelled: false,
    onlineProvider: "",
    onlineModel: "",
    onlineBaseUrl: "",
    apiKey: "",
    explicitConsent: false,
    connectionVerified: false,
    isTestingConnection: false,
    lastConnectionError: "",
    localStatus: null,
    deploymentInfo: null,
    backendUrl: "",
    localCompanionUrl: (() => {
      try {
        return localStorage.getItem("garrf_local_companion_url") || "http://127.0.0.1:8000";
      } catch {
        return "http://127.0.0.1:8000";
      }
    })(),
    hostedAppUrl: "https://garrf.in",
    backendStatus: window.location.protocol === "file:" ? "direct_file" : "checking",
    uploadedDocs: new Map(), // filename -> { doc_id, file_type, title }
    uploadedFiles: new Map(), // filename -> File
    syncedDocsByTarget: new Map(), // targetKey -> Set(docKey)
    visualAssetCache: new Map(), // key -> resolved data/asset URL
    activeFilename: null,
    activeDocId: null,
    activeLesson: null,
    uploadSeq: 0,
    lastAttemptedFilename: "",
    lastUploadError: "",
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
        model: NG.localProfile || "auto",
        profile_id: NG.localProfile || "auto",
        optimization_preference: NG.localPref || "balanced",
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

  function getAiReadinessState() {
    if (NG.isTestingConnection) return "testing";
    if (NG.mode === "garrf_anna_ai") {
      return NG.localStatus && NG.localStatus.ready ? "local_ready" : "local_missing";
    }
    if (NG.connectionVerified && NG.onlineProvider && NG.apiKey && NG.explicitConsent) {
      return "connected";
    }
    if (NG.lastConnectionError) return "connection_failed";
    if (NG.onlineProvider && NG.apiKey && NG.explicitConsent) return "configured_untested";
    return "not_configured";
  }

  function isAiReady() {
    const st = getAiReadinessState();
    return st === "connected" || st === "local_ready";
  }

  function syncWorkflowAvailability() {
    const hasDoc = Boolean((window.S && window.S.doc) || NG.activeDocId);
    const aiReady = isAiReady();
    const teachGroup = g("ngAiTeachGroup");
    const aiHintBtn = g("ngEnableAiHint");
    if (teachGroup) teachGroup.style.display = aiReady ? "inline-flex" : "none";
    if (aiHintBtn) {
      aiHintBtn.style.display = aiReady ? "none" : "";
      const st = getAiReadinessState();
      const icFn = window.ic || (() => "");
      if (st === "configured_untested") {
        aiHintBtn.innerHTML = icFn("flask") + " Test AI to Enable";
      } else if (st === "connection_failed") {
        aiHintBtn.innerHTML = icFn("alert") + " Retry AI Setup";
      } else {
        aiHintBtn.innerHTML = icFn("lock") + " Enable AI Teaching";
      }
    }
    const canRunBackendAi = hasDoc && aiReady && !NG.uploading && Boolean(NG.activeDocId);
    ["ngPrepareBtn", "ngLevelSelect", "ngStartTeachingBtn", "ngExportPptxBtn", "ngExportPptxDlgBtn", "btnUG", "btnPG", "qGo", "bMic"].forEach((id) => {
      const btn = g(id);
      if (btn) btn.disabled = !canRunBackendAi;
    });
    ["ngReadPdfBtn", "btnFigs", "btnTabs", "btnStudio", "btnExport"].forEach((id) => {
      const btn = g(id);
      if (btn) btn.disabled = !hasDoc;
    });
    const qIn = g("q");
    if (qIn) {
      qIn.placeholder = !hasDoc
        ? "Upload a document first…"
        : aiReady
        ? "Ask questions grounded in your uploaded document…"
        : "Reader active · Configure AI (⚙) to enable AI Q&A…";
    }
  }
  window.ngSyncWorkflowAvailability = syncWorkflowAvailability;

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
    if (badge) {
      badge.classList.remove("connected", "warn");
      const st = getAiReadinessState();
      const icFn = window.ic || (() => "");
      if (NG.mode === "garrf_anna_ai") {
        const label = (NG.localStatus && NG.localStatus.model_profile) || "Anna GARRF AI";
        badge.innerHTML = st === "local_ready" ? `${icFn("cpu")} ${escTxt(label)} (Ready)` : `${icFn("cpu")} ${escTxt(label)} (Setup Required)`;
        badge.classList.add(st === "local_ready" ? "connected" : "warn");
        badge.title = "Hardware-adaptive Anna GARRF local engine — click to configure AI settings";
      } else if (st === "testing") {
        badge.innerHTML = `${icFn("flask")} Testing AI Connection…`;
        badge.classList.add("warn");
      } else if (st === "connected") {
        badge.innerHTML = `${icFn("check")} Online API: ${escTxt(NG.onlineProvider)}${NG.onlineModel ? " · " + escTxt(NG.onlineModel) : ""}`;
        badge.classList.add("connected");
        badge.title = "Verified Online API session — click to configure AI settings";
      } else if (st === "connection_failed") {
        badge.innerHTML = `${icFn("alert")} Online API: ${escTxt(NG.onlineProvider || "Provider")} (Failed)`;
        badge.classList.add("warn");
        badge.title = NG.lastConnectionError || "Connection failed — click to retry";
      } else if (st === "configured_untested") {
        badge.innerHTML = `${icFn("cloud")} Online API: ${escTxt(NG.onlineProvider)} (Not Tested)`;
        badge.classList.add("warn");
        badge.title = "Connection not tested yet — click to test connection";
      } else {
        badge.innerHTML = `${icFn("settings")} Configure AI`;
        badge.title = "Click to configure Anna GARRF AI or Online API";
      }
    }
    syncWorkflowAvailability();
    if (window.AppNav && typeof window.AppNav.sync === "function") {
      window.AppNav.sync();
    }
  }

  function escTxt(s) {
    return String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  }

  function renderLocalStatusBox() {
    const box = g("ngLocalStatusBox");
    if (!box) return;
    if (!NG.localStatus) {
      box.textContent = "Checking local hardware and compatible Anna GARRF profiles…";
      return;
    }
    const s = NG.localStatus;
    const hwLine = `${escTxt(s.os || "")} · ${escTxt(s.cpu_model || "CPU")} (${s.cpu_physical_cores || "?"}C/${s.cpu_logical_threads || "?"}T) · RAM ${s.available_ram_gb ?? "?"}/${s.system_ram_gb ?? "?"} GB · GPU: ${s.gpu_name ? escTxt(s.gpu_name) + (s.gpu_is_integrated ? " (Integrated)" : ` (${s.available_vram_gb}/${s.vram_gb} GB VRAM)`) : "CPU-only"}`;
    const recSummary = escTxt(s.recommendation_summary || "");
    if (s.ready) {
      box.innerHTML = `<span style="color:#10b981;font-weight:700">✔ Ready · ${escTxt(s.model_profile)}</span> on ${escTxt(s.device_label)}<br><span style="color:var(--mut)">${hwLine}</span><br><span style="color:var(--ink-sec)">${recSummary}</span>`;
    } else {
      const issues = escTxt((s.issues || []).join(" "));
      box.innerHTML = `<span style="color:#f59e0b;font-weight:700">⚠ Setup Required</span> · Selected: <b>${escTxt(s.model_profile)}</b><br><span style="color:var(--mut)">${hwLine}</span><br><span style="color:var(--ink-sec)">${recSummary}</span><br><span style="color:var(--ink-sec)">${issues}</span><br><span style="color:var(--mut)">Use <b>Online API</b> mode or prepare the recommended local profile with explicit download approval.</span>`;
    }

    // Update profile dropdown labels & table honestly
    const profSel = g("ngLocalProfile");
    const profiles = Array.isArray(s.profiles) ? s.profiles : [];
    if (profSel && profiles.length) {
      const curVal = profSel.value || NG.localProfile || "auto";
      const recObj = profiles.find((p) => p.recommended);
      const opts = [
        `<option value="auto">Auto-Select (${recObj ? escTxt(recObj.display_name) : "Hardware Optimal"})</option>`,
        ...profiles.map((p) => {
          const tag = p.recommended
            ? (p.installed ? "Recommended · Installed" : "Recommended · Download")
            : !p.fits_hardware
            ? "Too Large for Hardware"
            : p.installed
            ? "Installed"
            : "Download Required";
          return `<option value="${escTxt(p.profile_id)}">${escTxt(p.display_name)} — ${tag} (~${p.estimated_disk_gb} GB)</option>`;
        }),
      ];
      profSel.innerHTML = opts.join("");
      profSel.value = curVal;
    }

    const tbl = g("ngProfileTable");
    if (tbl && profiles.length) {
      const rows = profiles
        .map((p) => {
          const badge = p.recommended ? "★ Rec" : p.installed ? "✔ Installed" : p.fits_hardware ? "⬇ Download" : "✖ Unsuitable";
          const bench = p.measured_tps ? `${p.measured_tps} tok/s` : "Not measured";
          return `<tr><td>${escTxt(p.display_name)}</td><td>${badge}</td><td>${escTxt(p.execution_device.toUpperCase())}/${escTxt(p.recommended_precision)}</td><td>~${p.estimated_disk_gb} GB</td><td>${bench}</td><td>${escTxt(p.reason)}</td></tr>`;
        })
        .join("");
      tbl.innerHTML = `<table class="ng-table" style="width:100%;font-size:11px"><tr><th>Profile</th><th>Status</th><th>Device</th><th>Disk</th><th>Benchmark</th><th>Fit Analysis</th></tr>${rows}</table>`;
    }
  }

  async function refreshLocalStatus() {
    if (NG.backendStatus === "direct_file") {
      NG.localStatus = null;
      const box = g("ngLocalStatusBox");
      if (box) {
        box.innerHTML = `<span style="color:#f59e0b;font-weight:700">⚠ Direct HTML Access Detected</span><br><span style="color:var(--ink-sec)">Basic PDF Reading works offline in this file. For Anna GARRF AI or AI Teaching, launch the local server or visit <a href="${NG.hostedAppUrl}" target="_blank" rel="noopener" style="color:var(--acc-hover)">${NG.hostedAppUrl}</a>.</span>`;
      }
      updateBadges();
      return;
    }
    try {
      const qs = `?profile_id=${encodeURIComponent(NG.localProfile || "auto")}&preference=${encodeURIComponent(NG.localPref || "balanced")}`;
      const targetUrl =
        NG.deploymentInfo && NG.deploymentInfo.cloud_hosted
          ? `${NG.localCompanionUrl.replace(/\/+$/, "")}/api/garrf-anna/status${qs}`
          : apiUrl(`/api/garrf-anna/status${qs}`);
      const res = await fetch(targetUrl);
      if (res.ok) {
        NG.localStatus = await res.json();
        renderLocalStatusBox();
        updateBadges();
      }
    } catch {
      if (NG.deploymentInfo && NG.deploymentInfo.cloud_hosted) {
        NG.localStatus = null;
        const box = g("ngLocalStatusBox");
        if (box) {
          box.innerHTML = `<span style="color:#f59e0b;font-weight:700">⚠ Local Engine Companion Not Reachable</span><br><span style="color:var(--ink-sec)">Render handles hosted services and Online API. To execute local models on your own CPU/GPU, start the local companion on <code>${NG.localCompanionUrl}</code>, or switch to <b>Online API</b>.</span>`;
        }
        updateBadges();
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
    if (g("ngLocalPref")) g("ngLocalPref").value = NG.localPref || "balanced";
    if (g("ngLocalProfile")) g("ngLocalProfile").value = NG.localProfile || "auto";
    if (g("ngPrepStrategy")) g("ngPrepStrategy").value = NG.prepStrategy || "fully_prepared";
    const def = ONLINE_CATALOG[NG.onlineProvider];
    g("ngOnlineBaseWrap").style.display = def && def.needsBase ? "block" : "none";
    populateModelSuggestions(NG.onlineProvider);
  }

  function readDialogToState() {
    const prevProv = NG.onlineProvider;
    const prevKey = NG.apiKey;
    const prevBase = NG.onlineBaseUrl;
    const prevConsent = NG.explicitConsent;
    NG.mode = g("ngModeSelect").value;
    if (g("ngLocalPref")) NG.localPref = g("ngLocalPref").value || "balanced";
    if (g("ngLocalProfile")) NG.localProfile = g("ngLocalProfile").value || "auto";
    if (g("ngPrepStrategy")) NG.prepStrategy = g("ngPrepStrategy").value || "fully_prepared";
    NG.onlineProvider = g("ngOnlineProvider").value;
    NG.onlineModel = g("ngOnlineModel").value.trim();
    NG.onlineBaseUrl = g("ngOnlineBaseUrl").value.trim();
    NG.apiKey = g("ngOnlineKey").value.trim();
    NG.explicitConsent = Boolean(g("ngOnlineConsent").checked);
    if (
      prevProv !== NG.onlineProvider ||
      prevKey !== NG.apiKey ||
      prevBase !== NG.onlineBaseUrl ||
      prevConsent !== NG.explicitConsent
    ) {
      NG.connectionVerified = false;
      NG.lastConnectionError = "";
    }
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
    NG.isTestingConnection = true;
    NG.lastConnectionError = "";
    updateBadges();
    out.textContent = "Testing connection…";
    out.style.color = "#E8D3A5";
    try {
      const res = await apiFetch("/api/providers/test", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(buildProviderConfig()),
      });
      const data = await res.json();
      NG.isTestingConnection = false;
      if (!res.ok) {
        NG.connectionVerified = false;
        NG.lastConnectionError = data.detail || "Connection failed";
        out.textContent = "✖ " + NG.lastConnectionError;
        out.style.color = "#ef4444";
        updateBadges();
        return;
      }
      NG.connectionVerified = Boolean(data.ok);
      NG.lastConnectionError = data.ok ? "" : (data.message || "Provider check incomplete");
      if (data.ok && Array.isArray(data.models) && data.models.length) {
        populateModelSuggestions(NG.onlineProvider, data.models);
      }
      out.textContent = (data.ok ? "✔ " : "⚠ ") + data.message;
      out.style.color = data.ok ? "#10b981" : "#f59e0b";
      updateBadges();
      if (data.ok && typeof window.toast === "function") {
        window.toast("✔ AI connected! AI Teaching & Export controls are now enabled.");
      }
    } catch (err) {
      NG.isTestingConnection = false;
      NG.connectionVerified = false;
      const friendly =
        NG.mode === "garrf_anna_ai" && NG.deploymentInfo?.cloud_hosted
          ? `Local companion not running at ${NG.localCompanionUrl}. Download & run start_local_ai.bat (or run: python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000) in your project folder on this PC, then click Check. Or switch to Online API.`
          : "Backend error: " + err.message;
      NG.lastConnectionError = friendly;
      out.textContent = "✖ " + friendly;
      out.style.color = NG.mode === "garrf_anna_ai" ? "#f59e0b" : "#ef4444";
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

    const aiHintBtn = g("ngEnableAiHint");
    if (aiHintBtn) {
      aiHintBtn.addEventListener("click", () => {
        syncDialogFromState();
        refreshLocalStatus();
        g("dlg").showModal();
      });
    }

    const cfgBtn = g("cfgBtn");
    if (cfgBtn) {
      cfgBtn.innerHTML = (window.ic ? window.ic("settings") + " " : "") + "AI & Avatar Setup";
      cfgBtn.addEventListener("click", () => {
        document.getElementById("voiceSettingsPop")?.classList.remove("on");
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
          ts.style.color = "#A99D88";
        }
        syncDialogFromState();
      });
    }

    ["ngOnlineKey", "ngOnlineModel", "ngOnlineBaseUrl", "ngOnlineConsent"].forEach((id) => {
      const el = g(id);
      if (el) {
        el.addEventListener(el.type === "checkbox" ? "change" : "input", () => {
          NG.connectionVerified = false;
          NG.lastConnectionError = "";
          readDialogToState();
        });
      }
    });

    const localUrlInput = g("ngLocalCompanionInput");
    if (localUrlInput) {
      localUrlInput.value = NG.localCompanionUrl;
      localUrlInput.addEventListener("change", () => {
        const cleaned = localUrlInput.value.trim().replace(/\/+$/, "") || "http://127.0.0.1:8000";
        NG.localCompanionUrl = cleaned;
        try {
          localStorage.setItem("garrf_local_companion_url", cleaned);
        } catch {}
        refreshLocalStatus();
      });
    }
    const reconnectBtn = g("ngLocalReconnectBtn");
    if (reconnectBtn) {
      reconnectBtn.addEventListener("click", () => {
        if (localUrlInput) {
          NG.localCompanionUrl = localUrlInput.value.trim().replace(/\/+$/, "") || "http://127.0.0.1:8000";
          try {
            localStorage.setItem("garrf_local_companion_url", NG.localCompanionUrl);
          } catch {}
        }
        refreshLocalStatus();
      });
    }
    const copyCmdBtn = g("ngCopyCompanionCmdBtn");
    if (copyCmdBtn) {
      copyCmdBtn.addEventListener("click", async () => {
        const cmd = "python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000";
        try {
          await navigator.clipboard.writeText(cmd);
          window.toast?.("Copied command! Run it in your Anna-GARRF-AI project folder.");
        } catch {
          window.prompt("Copy and run this command in your Anna-GARRF-AI folder:", cmd);
        }
      });
    }
    const dlBatBtn = g("ngDownloadLauncherBtn");
    if (dlBatBtn) {
      dlBatBtn.addEventListener("click", () => {
        const bat = [
          "@echo off",
          "title Anna GARRF AI - Local CPU/GPU Companion",
          "echo Starting Local AI Companion on http://127.0.0.1:8000 ...",
          "echo Keep this window open while using Anna GARRF AI (Local Engine) from Render.",
          "python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000",
          "pause",
        ].join("\r\n");
        const blob = new Blob([bat], { type: "application/octet-stream" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = "start_local_ai.bat";
        document.body.appendChild(a);
        a.click();
        a.remove();
        setTimeout(() => URL.revokeObjectURL(url), 2000);
        window.toast?.("Downloaded start_local_ai.bat — place in your project folder and double-click it.");
      });
    }

    const testBtn = g("ngTestBtn");
    if (testBtn) testBtn.addEventListener("click", testConnection);

    const localPrefSel = g("ngLocalPref");
    if (localPrefSel) {
      localPrefSel.addEventListener("change", () => {
        NG.localPref = localPrefSel.value;
        refreshLocalStatus();
      });
    }

    const localProfSel = g("ngLocalProfile");
    if (localProfSel) {
      localProfSel.addEventListener("change", () => {
        NG.localProfile = localProfSel.value;
        const pInfo = (NG.localStatus?.profiles || []).find((p) => p.profile_id === NG.localProfile);
        if (pInfo && !pInfo.fits_hardware && typeof window.toast === "function") {
          window.toast(`⚠ ${pInfo.display_name}: ${pInfo.reason}`, 4500);
        }
        refreshLocalStatus();
      });
    }

    const benchBtn = g("ngBenchmarkBtn");
    if (benchBtn) {
      benchBtn.addEventListener("click", async () => {
        const st = g("ngBenchStatus");
        if (st) st.textContent = "Running lightweight benchmark…";
        try {
          const target =
            NG.deploymentInfo && NG.deploymentInfo.cloud_hosted
              ? `${NG.localCompanionUrl.replace(/\/+$/, "")}/api/garrf-anna/benchmark`
              : apiUrl("/api/garrf-anna/benchmark");
          const res = await fetch(target, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ profile_id: NG.localProfile || "auto" }),
          });
          const data = await res.json();
          if (!res.ok || !data.ok) {
            if (st) st.textContent = data.detail || data.message || "Benchmark unavailable (weights not installed).";
            return;
          }
          if (st) {
            st.textContent = `✔ ${data.profile_id}: load ${data.load_time_seconds}s · ${data.tokens_per_second} tok/s · JSON ${data.structured_json_valid ? "OK" : "Fallback"}`;
          }
          refreshLocalStatus();
        } catch (err) {
          if (st) st.textContent = "Benchmark error: " + err.message;
        }
      });
    }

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
    if (typeof window.ngSyncWorkflowAvailability === "function") {
      window.ngSyncWorkflowAvailability();
      return;
    }
    ["ngPrepareBtn", "ngLevelSelect", "ngStartTeachingBtn", "ngExportPptxBtn", "ngExportPptxDlgBtn", "btnUG", "btnPG", "btnExport", "qGo", "bMic"].forEach((id) => {
      const btn = g(id);
      if (btn) btn.disabled = !enabled;
    });
  }

  async function syncFileToBackend(file) {
    if (!file) return null;
    const ext = (file.name.split(".").pop() || "").toLowerCase();
    if (!["pdf", "pptx", "docx", "txt"].includes(ext)) return null;
    NG.uploadedFiles.set(file.name, file);
    NG.lastAttemptedFilename = file.name;
    NG.lastUploadError = "";
    NG.uploadSeq = (NG.uploadSeq || 0) + 1;
    const myUploadSeq = NG.uploadSeq;
    NG.uploading = true;
    NG.activeFilename = null;
    NG.activeDocId = null;
    NG.activeLesson = null;
    if (window.AnnaTeachingController) {
      window.AnnaTeachingController.cancelAllAudio();
      window.AnnaTeachingController.lesson = null;
      window.AnnaTeachingController.preparedSlides = [];
      window.AnnaTeachingController.setWorkflowState("idle");
    }
    syncWorkflowAvailability();

    const t0 = Date.now();
    const badge = g("ngRagStatus");
    const showProgress = (msg) => {
      if (badge) {
        badge.textContent = msg;
        badge.style.color = "#E8D3A5";
      }
      window.AppNav?.setUploadState?.({
        phase: "uploading_backend",
        filename: file.name,
        msg,
        error: "",
      });
    };
    showProgress(`Uploading ${file.name} to AI backend…`);
    const tickTimer = setInterval(() => {
      if (myUploadSeq !== NG.uploadSeq) {
        clearInterval(tickTimer);
        return;
      }
      const sec = Math.max(1, Math.round((Date.now() - t0) / 1000));
      const wake = sec >= 6 ? " (server may be waking up — please wait…)" : "";
      showProgress(`Uploading & indexing ${file.name}… ${sec}s${wake}`);
    }, 1000);

    const fd = new FormData();
    fd.append("file", file);
    fd.append("session_id", SESSION_ID);
    const ac = typeof AbortController === "function" ? new AbortController() : null;
    const to = ac ? setTimeout(() => ac.abort(), 65000) : null;
    try {
      const res = await apiFetch("/api/documents/upload", { method: "POST", body: fd, signal: ac?.signal });
      clearInterval(tickTimer);
      if (to) clearTimeout(to);
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        const msg =
          res.status >= 500
            ? `AI backend unavailable (HTTP ${res.status}). Reader works offline — retry upload for AI Teaching.`
            : `Upload error (${res.status}): ${err.detail || file.name}`;
        if (myUploadSeq === NG.uploadSeq) {
          NG.lastUploadError = msg;
          window.AppNav?.setUploadState?.({ phase: "error", filename: file.name, msg: "", error: msg });
        }
        if (badge) {
          badge.textContent = msg;
          badge.style.color = res.status >= 500 ? "#f59e0b" : "#ef4444";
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
        // Guard against slower earlier uploads overwriting a newer selected document
        if (myUploadSeq !== NG.uploadSeq) {
          return data.document;
        }
        NG.activeFilename = file.name;
        NG.activeDocId = data.document.doc_id;
        NG.activeLesson = null;
        NG.lastUploadError = "";
        if (window.AnnaTeachingController) {
          window.AnnaTeachingController.setWorkflowState("document_loaded");
        }
        // Populate authentic server-rendered PPTX slide URLs when available
        if (ext === "pptx" && Array.isArray(data.document.pages)) {
          window.S = window.S || {};
          window.S.pptxSlideRenders = window.S.pptxSlideRenders || {};
          data.document.pages.forEach((pg) => {
            if (pg.slide_render_url) {
              window.S.pptxSlideRenders[pg.number] = /^https?:|^data:/.test(pg.slide_render_url)
                ? pg.slide_render_url
                : apiUrl(pg.slide_render_url);
            }
          });
          if (window.S.kind === "pptx" && typeof window.showPage === "function") {
            window.showPage(window.S.page || 1);
          }
        }
        const okMsg = `Uploaded & indexed: ${data.document.filename} (${data.document.total_pages} ${ext === "pptx" ? "slides" : "pages"}, ${data.chunk_count} chunks)`;
        if (badge) {
          badge.textContent = `${data.document.filename} (${data.document.total_pages} ${ext === "pptx" ? "slides" : "pages"}, ${data.chunk_count} chunks)`;
          badge.style.color = "#10b981";
        }
        window.AppNav?.setUploadState?.({
          phase: "ready",
          filename: data.document.filename,
          msg: okMsg,
          error: "",
          advance: true,
        });
        window.AppNav?.sync?.();
        return data.document;
      }
    } catch (err) {
      clearInterval(tickTimer);
      if (to) clearTimeout(to);
      const isTimeout = err && (err.name === "AbortError" || /abort/i.test(String(err.message || "")));
      const msg =
        NG.backendStatus === "direct_file"
          ? "Direct file mode: Basic PDF Reader works offline. Open the server URL for AI Teaching."
          : isTimeout
          ? `Upload timed out after 65s while indexing ${file.name}. Click Retry Upload.`
          : `Could not reach backend (${err.message || "network error"}). Click Retry Upload or use Document Reader offline.`;
      if (myUploadSeq === NG.uploadSeq) {
        NG.lastUploadError = msg;
        window.AppNav?.setUploadState?.({ phase: "error", filename: file.name, msg: "", error: msg });
      }
      if (badge) {
        badge.textContent = msg;
        badge.style.color = "#f59e0b";
      }
    } finally {
      clearInterval(tickTimer);
      if (to) clearTimeout(to);
      if (myUploadSeq === NG.uploadSeq) {
        NG.uploading = false;
        syncWorkflowAvailability();
        window.AppNav?.sync?.();
      }
    }
    return null;
  }

  async function handleUploadedBatch(files, opts = {}) {
    const list = [...(files || [])].filter(Boolean);
    if (!list.length) return;
    let lastDoc = null;
    for (const f of list) {
      const doc = await syncFileToBackend(f);
      if (doc) lastDoc = doc;
    }
    if (!lastDoc) return;
    const ext = (lastDoc.file_type || lastDoc.filename?.split(".").pop() || "").toLowerCase();
    const levelSel = g("ngLevelSelect");
    const lvl = levelSel ? levelSel.value.toUpperCase() : "UG";
    if (ext === "pptx") {
      if (typeof window.toast === "function") {
        window.toast(`Original PowerPoint (${lastDoc.total_pages} slides) loaded. Click AI Teaching (${lvl}) or Prepare to begin.`, 4500);
      }
    } else if (ext === "pdf" || ext === "docx" || ext === "doc") {
      if (typeof window.toast === "function") {
        window.toast(`Document (${lastDoc.total_pages} pages) loaded. Choose Read or AI Teaching (${lvl}).`, 4500);
      }
    }
  }
  window.ngHandleUploadedBatch = handleUploadedBatch;

  function hookFileUploads() {
    // Upload inputs and drag-and-drop are routed through index.html handleIncomingFiles -> window.ngHandleUploadedBatch
    // so files sync once without race conditions and trigger PPTX/PDF workflows automatically.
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

  window.ngSyncRestoredDocs = async function (docsList) {
    for (const item of docsList || []) {
      const bytes = item.sourceBytes || item.pdfBytes;
      if (!bytes || !item.name) continue;
      const mime = item.kind === "pptx"
        ? "application/vnd.openxmlformats-officedocument.presentationml.presentation"
        : item.kind === "docx"
        ? "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        : "application/pdf";
      try {
        const f = new File([bytes], item.name, { type: mime });
        await syncFileToBackend(f);
      } catch {}
    }
  };

  function setPrepBar(visible, stageText = "", pct = null, metaText = "", isError = false) {
    const bar = g("ngPrepBar");
    if (!bar) return;
    bar.style.display = visible ? "flex" : "none";
    const st = g("ngPrepStage");
    const fill = g("ngPrepFill");
    const meta = g("ngPrepMeta");
    const retryBtn = g("ngRetryPrepBtn");
    if (st && stageText) {
      st.textContent = stageText;
      st.style.color = isError ? "#f87171" : "var(--acc-hover)";
    }
    if (fill) {
      if (pct === null || pct === undefined || Number.isNaN(Number(pct))) {
        fill.classList.add("indeterminate");
        fill.style.width = "42%";
      } else {
        fill.classList.remove("indeterminate");
        fill.style.width = `${Math.max(0, Math.min(100, Number(pct)))}%`;
      }
      fill.style.background = isError ? "#dc2626" : "var(--acc)";
    }
    if (meta) meta.textContent = metaText;
    if (retryBtn) retryBtn.style.display = isError ? "" : "none";
    if (window.AppNav && typeof window.AppNav.updatePrepProgress === "function") {
      window.AppNav.updatePrepProgress(visible, stageText, pct, metaText, isError);
    }
  }

  let lastPrepOptions = {};
  async function generateLessonIfNeeded(options = {}) {
    if (NG.isPreparing) {
      throw new Error("Lecture preparation is already running — please wait or click Cancel first.");
    }
    NG.isPreparing = true;
    try {
      return await _generateLessonIfNeededInner(options);
    } finally {
      NG.isPreparing = false;
    }
  }
  async function _generateLessonIfNeededInner(options = {}) {
    lastPrepOptions = { ...options };
    await ensureActiveDocOnCurrentTarget();
    if (!NG.activeDocId) {
      throw new Error("Please upload a PDF, PPTX, or DOCX document first.");
    }
    const strategy = options.preparation_strategy || NG.prepStrategy || "fully_prepared";
    const level = options.level || (g("ngLevelSelect")?.value) || "ug";
    const style = options.style || "indian";
    const depth = options.depth || "standard";
    if (
      NG.activeLesson &&
      NG.activeLesson.source_doc_id === NG.activeDocId &&
      NG.activeLesson.preparation_strategy === strategy &&
      NG.activeLesson.audience_level === level &&
      NG.activeLesson.teaching_style === style &&
      !options.force
    ) {
      return NG.activeLesson;
    }

    const themeSel = g("ngPptxThemeSel");
    const theme = options.theme || (themeSel ? themeSel.value : NG.selectedTheme) || "garrf_institutional";
    NG.selectedTheme = theme;

    const statusBadge = g("ngRagStatus");
    if (statusBadge) statusBadge.textContent = `Preparing ${level.toUpperCase()} lecture…`;
    if (window.AnnaTeachingController) {
      window.AnnaTeachingController.setWorkflowState("preparing", `Preparing ${level.toUpperCase()} lecture…`);
    }
    setPrepBar(true, "Initializing preparation pipeline…", null, `${level.toUpperCase()} · ${strategy.replace("_", " ")}`);

    NG.prepCancelled = false;
    const cfg = hasConfiguredAI() ? buildProviderConfig() : null;
    const customInstructions = (options.custom_instructions !== undefined ? options.custom_instructions : (g("ngCustomInstr")?.value || "")).trim();
    const payload = {
      session_id: SESSION_ID,
      doc_id: NG.activeDocId,
      audience_level: level,
      teaching_style: style,
      teaching_depth: depth,
      duration_minutes: options.duration || 20,
      theme,
      preparation_strategy: strategy,
      custom_instructions: customInstructions,
      config: cfg,
      allow_deterministic_fallback: true,
      bypass_cache: Boolean(options.force),
    };

    try {
      const asyncRes = await apiFetch("/api/lessons/generate-async", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (asyncRes.ok) {
        const jobInfo = await asyncRes.json();
        NG.activeJobId = jobInfo.job_id;
        let lessonId = jobInfo.lesson_id;
        while (!NG.prepCancelled) {
          const stRes = await apiFetch(`/api/jobs/${encodeURIComponent(NG.activeJobId)}`);
          if (!stRes.ok) break;
          const st = await stRes.json();
          const etaPart = st.eta_seconds != null && st.eta_seconds > 0 ? ` · ETA ~${Math.round(st.eta_seconds)}s` : "";
          const slidePart = st.total_slides ? ` · Slides ${st.completed_slides}/${st.total_slides}` : "";
          const segPart = st.total_segments ? ` · Segs ${st.completed_segments}/${st.total_segments}` : "";
          const hasMeasured = Boolean(st.total_slides || Number(st.progress) > 0);
          const pct = hasMeasured ? Math.min(99, Math.max(1, Number(st.progress || 0))) : null;
          const pctText = pct !== null ? `${pct}% · ` : "";
          setPrepBar(true, st.message || st.stage || "Preparing…", pct, `${pctText}${st.elapsed_seconds || 0}s${slidePart}${segPart}${etaPart}`);
          if (st.status === "completed" && st.lesson_id) {
            lessonId = st.lesson_id;
            break;
          }
          if (st.status === "cancelled") {
            throw new Error("Lecture preparation cancelled.");
          }
          if (st.status === "failed") {
            throw new Error(st.error || st.message || "Lecture preparation failed.");
          }
          await new Promise((r) => setTimeout(r, 320));
        }
        if (NG.prepCancelled) throw new Error("Lecture preparation cancelled.");
        if (lessonId) {
          setPrepBar(true, "Validating visuals & preparing narration segments…", null, "Finalizing lesson…");
          const lRes = await apiFetch(`/api/lessons/${encodeURIComponent(SESSION_ID)}/${encodeURIComponent(lessonId)}`);
          if (lRes.ok) {
            const lesson = await lRes.json();
            NG.activeLesson = lesson;
            if (statusBadge) {
              const cacheNote = lesson.cache_hit ? " · Cached" : "";
              statusBadge.textContent = `Ready (${level.toUpperCase()}): ${lesson.slides.length} slides (${lesson.provider_used}${cacheNote})`;
            }
            setPrepBar(false);
            NG.activeJobId = null;
            return lesson;
          }
        }
      }
    } catch (err) {
      NG.activeJobId = null;
      if (String(err?.message || "").includes("cancelled")) {
        setPrepBar(false);
        if (window.AnnaTeachingController) window.AnnaTeachingController.setWorkflowState("document_loaded");
        throw err;
      }
      setPrepBar(true, `Preparation warning: ${err.message}`, 0, "Click Retry or use fallback", true);
    }

    // Fallback to direct synchronous endpoint
    const res = await apiFetch("/api/lessons/generate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!res.ok) {
      const errData = await res.json().catch(() => ({}));
      const msg = errData.detail || "Lesson generation failed";
      setPrepBar(true, `Error: ${msg}`, 0, "Preparation failed — Retry", true);
      if (window.AnnaTeachingController) window.AnnaTeachingController.setWorkflowState("error", msg);
      throw new Error(msg);
    }
    const lesson = await res.json();
    NG.activeLesson = lesson;
    setPrepBar(false);
    if (statusBadge) {
      statusBadge.textContent = `Ready (${level.toUpperCase()}): ${lesson.slides.length} slides (${lesson.provider_used})`;
    }
    return lesson;
  }

  async function startIntelligentTeaching(options = {}) {
    const autoStart = options.autoStart !== undefined ? Boolean(options.autoStart) : true;
    try {
      if (typeof window.stopSpeech === "function") window.stopSpeech();
      if (!NG.activeDocId) {
        if (typeof window.toast === "function") {
          window.toast(
            NG.backendStatus === "offline" || NG.backendStatus === "direct_file"
              ? "AI Teaching requires the hosted/local backend. Use 📖 Read Document for offline reading."
              : "Please upload a PDF, PPTX, or DOCX first."
          );
        }
        return null;
      }
      if (autoStart) {
        if (typeof window.ngArmSpeech === "function") window.ngArmSpeech();
        if (typeof window.primeSpeech === "function") window.primeSpeech();
      }
      const lesson = await generateLessonIfNeeded(options);
      if (window.AnnaTeachingController) {
        await window.AnnaTeachingController.loadLesson(lesson, SESSION_ID);
        await window.AnnaTeachingController.openClassroomAndStart(autoStart);
      }
      return lesson;
    } catch (err) {
      if (typeof window.toast === "function") window.toast("AI Teaching notice: " + err.message, 4500);
      return null;
    }
  }
  window.ngPrepareAndStart = startIntelligentTeaching;

  async function downloadEditablePptx(themeOverride) {
    try {
      const activeSaved = NG.activeLesson || window.AnnaTeachingController?.lesson || null;
      if (!NG.activeDocId && !activeSaved) {
        if (typeof window.toast === "function") window.toast("Please upload a PDF/DOCX/PPTX document or open a saved lecture first.");
        return;
      }
      const theme = themeOverride || g("ngPptxThemeSel")?.value || NG.selectedTheme || "garrf_institutional";
      const lesson = NG.activeDocId ? await generateLessonIfNeeded({ theme }) : activeSaved;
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

  async function resolveVisualAsset(slide, ve) {
    if (!ve) return "";
    if (ve.data_url) return ve.data_url;
    const key = `${NG.activeDocId || "doc"}::${slide?.slide_id || "sl"}::${ve.element_id || ""}`;
    if (NG.visualAssetCache.has(key)) return NG.visualAssetCache.get(key);

    if (ve.asset_url) {
      const fullUrl = /^https?:|^data:/.test(ve.asset_url) ? ve.asset_url : apiUrl(ve.asset_url);
      NG.visualAssetCache.set(key, fullUrl);
      return fullUrl;
    }

    const pgNum = ve.page_or_slide || (slide?.source_refs && slide.source_refs[0]) || 1;
    // Try browser PDF.js normalized bbox crop (handles both raster images & vector diagrams on Render/local)
    if (ve.bbox && window.S && window.S.kind === "pdf" && window.S.pdf && typeof window.cropPageRegion === "function") {
      try {
        const P = (window.S.pages && window.S.pages[pgNum]) || { W: 612, H: 792 };
        const rect = {
          x: Math.max(0, ve.bbox.x0 * P.W),
          y: Math.max(0, ve.bbox.y0 * P.H),
          w: Math.max(20, (ve.bbox.x1 - ve.bbox.x0) * P.W),
          h: Math.max(20, (ve.bbox.y1 - ve.bbox.y0) * P.H),
        };
        const cropped = await window.cropPageRegion(pgNum, rect, 10, 2.2);
        if (cropped) {
          NG.visualAssetCache.set(key, cropped);
          return cropped;
        }
      } catch {}
    }

    // Try matching figure/slide image extracted in S.doc.figs (for PPTX/PDF fallback)
    if (window.S && window.S.doc && Array.isArray(window.S.doc.figs)) {
      const cap = (ve.caption || ve.title || "").toLowerCase();
      const figMatch =
        window.S.doc.figs.find((f) => f.page === pgNum && cap && (f.text || "").toLowerCase().includes(cap.slice(0, 12))) ||
        window.S.doc.figs.find((f) => f.page === pgNum);
      if (figMatch) {
        try {
          const url = figMatch.dataUrl || (typeof window.smartMediaCrop === "function" ? await window.smartMediaCrop(figMatch) : "");
          if (url) {
            NG.visualAssetCache.set(key, url);
            return url;
          }
        } catch {}
      }
    }
    return "";
  }
  window.ngResolveVisualAsset = resolveVisualAsset;

  window.ngSyncEditedSlideFromOC = async (idx, ocSlide) => {
    const ctrl = window.AnnaTeachingController;
    if (!ctrl || !ctrl.hasActiveLesson()) return;
    const target = ctrl.lesson.slides[idx];
    if (!target || !ocSlide) return;
    target.title = ocSlide.title || target.title;
    target.visible_bullets = Array.isArray(ocSlide.bullets) ? [...ocSlide.bullets] : target.visible_bullets;
    target.practical_example = ocSlide.insight ?? target.practical_example;
    target.understanding_question = ocSlide.tip ?? target.understanding_question;
    target.teacher_narration = ocSlide.narration || target.teacher_narration;
    target.speaker_notes = ocSlide.narration || target.speaker_notes;
    target.narration_segments = (target.visible_bullets || []).map((b, bi) => ({
      segment_id: `${target.slide_id}_edit_seg${bi + 1}`,
      spoken_text: b,
      target_element_id: `${target.slide_id}_b${bi + 1}`,
      pose: bi % 2 === 0 ? "point" : "explain",
      pause_ms: 250,
    }));
    ctrl.preparedSlides[idx] = null;
    if (idx === ctrl.slideIdx) {
      await ctrl.renderCurrentSlide();
    }
    try {
      await apiFetch(
        `/api/lessons/${encodeURIComponent(SESSION_ID)}/${encodeURIComponent(ctrl.lesson.lesson_id)}/slides/${encodeURIComponent(target.slide_id)}`,
        {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(target),
        }
      );
    } catch {}
  };

  function wireClassroomAndExportButtons() {
    const startBtn = g("ngStartTeachingBtn");
    if (startBtn) startBtn.addEventListener("click", () => startIntelligentTeaching({ autoStart: true }));

    const prepBtn = g("ngPrepareBtn");
    if (prepBtn) prepBtn.addEventListener("click", () => startIntelligentTeaching({ autoStart: false }));

    const retryBtn = g("ngRetryPrepBtn");
    if (retryBtn) retryBtn.addEventListener("click", () => startIntelligentTeaching({ ...lastPrepOptions, force: true, autoStart: true }));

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

    const arm = () => {
      if (typeof window.ngArmSpeech === "function") window.ngArmSpeech();
    };

    const ocStart = g("ocStart");
    if (ocStart) {
      ocStart.addEventListener(
        "click",
        (e) => {
          if (ctrl() && ctrl().hasActiveLesson()) {
            e.stopImmediatePropagation();
            arm();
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
            if (!["ready", "paused", "stopped"].includes(ctrl().state)) arm();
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
            if (!["ready", "paused", "stopped"].includes(ctrl().state)) arm();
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
            const icFn = window.ic || (() => "");
            if (ctrl().state === "paused") {
              ocPause.innerHTML = icFn("pause") + " Pause";
              arm();
              ctrl().resume();
            } else {
              ocPause.innerHTML = icFn("play") + " Resume";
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
            arm();
            ctrl().continueTeaching();
          }
        },
        true
      );
    }

    const ocAutoPlay = g("ocAutoPlay");
    if (ocAutoPlay) {
      ocAutoPlay.addEventListener(
        "change",
        (e) => {
          if (ctrl() && ctrl().hasActiveLesson()) {
            e.stopImmediatePropagation();
            if (ocAutoPlay.checked) arm();
            ctrl().onAutoToggle(Boolean(ocAutoPlay.checked));
          }
        },
        true
      );
    }

    const ocReEnrichBtn = g("ocReEnrichBtn");
    if (ocReEnrichBtn) {
      ocReEnrichBtn.addEventListener(
        "click",
        async (e) => {
          if (ctrl() && ctrl().hasActiveLesson()) {
            e.stopImmediatePropagation();
            arm();
            const drop = g("ocToolsDrop");
            if (drop) drop.classList.remove("on");
            const sl = ctrl().lesson.slides[ctrl().slideIdx];
            if (!sl) return;
            try {
              const res = await apiFetch("/api/lessons/regenerate-slide", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                  session_id: SESSION_ID,
                  lesson_id: ctrl().lesson.lesson_id,
                  slide_id: sl.slide_id,
                  config: hasConfiguredAI() ? buildProviderConfig() : null,
                  allow_deterministic_fallback: true,
                }),
              });
              if (res.ok) {
                const updated = await res.json();
                ctrl().lesson.slides[ctrl().slideIdx] = updated;
                ctrl().preparedSlides[ctrl().slideIdx] = null;
                ctrl()._syncLegacyOCSlides();
                await ctrl().playFrom(ctrl().slideIdx, 0);
                if (typeof window.toast === "function") window.toast("✔ Slide re-generated via AI.");
              }
            } catch (err) {
              if (typeof window.toast === "function") window.toast("Slide regenerate error: " + err.message);
            }
          }
        },
        true
      );
    }

    const ocMaxBtn = g("ocMaxBtn");
    if (ocMaxBtn) {
      ocMaxBtn.addEventListener("click", () => {
        setTimeout(() => ctrl()?.fitBoardContent(), 140);
      });
    }
    document.addEventListener("fullscreenchange", () => {
      setTimeout(() => ctrl()?.fitBoardContent(), 140);
    });

    const ocRepeatBtn = g("ocRepeatBtn");
    if (ocRepeatBtn) {
      ocRepeatBtn.addEventListener(
        "click",
        (e) => {
          if (ctrl() && ctrl().hasActiveLesson()) {
            e.stopImmediatePropagation();
            arm();
            ctrl().repeatSlide();
          }
        },
        true
      );
    }

    const ocStopBtn = g("ocStopBtn");
    if (ocStopBtn) {
      ocStopBtn.addEventListener(
        "click",
        (e) => {
          if (ctrl() && ctrl().hasActiveLesson()) {
            e.stopImmediatePropagation();
            ctrl().stop();
          }
        },
        true
      );
    }

    const ocSlideSel = g("ocSlideSel");
    if (ocSlideSel) {
      ocSlideSel.addEventListener("change", (e) => {
        const idx = Number(e.target.value);
        if (ctrl() && ctrl().hasActiveLesson()) {
          if (["speaking", "transitioning", "answering"].includes(ctrl().state)) arm();
          ctrl().goToSlide(idx);
        } else if (typeof window.ocGoTo === "function") {
          window.ocGoTo(idx);
        }
      });
    }

    const cancelPrepBtn = g("ngCancelPrepBtn");
    if (cancelPrepBtn) {
      cancelPrepBtn.addEventListener("click", async () => {
        NG.prepCancelled = true;
        if (NG.activeJobId) {
          try {
            await apiFetch(`/api/jobs/${encodeURIComponent(NG.activeJobId)}/cancel`, { method: "POST" });
          } catch {}
        }
        setPrepBar(false);
      });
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
              arm();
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
              arm();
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
            arm();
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
        return ready ? "Anna GARRF AI (Ready)" : "Anna GARRF AI (Setup Req.)";
      }
      if (NG.connectionVerified && NG.onlineProvider && NG.apiKey && NG.explicitConsent) {
        return `Online API: ${NG.onlineProvider}${NG.onlineModel ? " · " + NG.onlineModel : ""}`;
      }
      if (NG.onlineProvider && NG.apiKey && NG.explicitConsent) {
        return `Online API: ${NG.onlineProvider} (Not Tested)`;
      }
      return "Configure AI";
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
    const origQuick = window.ocQuickAction;
    if (typeof origQuick === "function") {
      window.ocQuickAction = async (action) => {
        if (typeof window.ngArmSpeech === "function") window.ngArmSpeech();
        const ctrl = window.AnnaTeachingController;
        if (ctrl && ctrl.hasActiveLesson() && (action === "simplify" || action === "deepdive")) {
          return ctrl.explainVariant(action === "simplify" ? "simpler" : "deeper");
        }
        return origQuick(action);
      };
    }
  }

  window.AnnaNextGenBridge = {
    getSessionId: () => SESSION_ID,
    getState: () => NG,
    getAiReadinessState,
    isAiReady,
    getAppState: () => ({
      documentLoaded: Boolean((window.S && window.S.doc) || NG.activeDocId),
      documentType: window.S?.kind || null,
      aiState: getAiReadinessState(),
      aiReady: isAiReady(),
      playback: window.AnnaTeachingController?.getSnapshot?.() || null,
    }),
    getConfig: buildProviderConfig,
    apiUrl,
    apiFetch,
    generateLessonIfNeeded,
    startIntelligentTeaching,
    downloadEditablePptx,
    retryLastUpload: async () => {
      const f = NG.lastAttemptedFilename ? NG.uploadedFiles.get(NG.lastAttemptedFilename) : null;
      if (f) return syncFileToBackend(f);
      return null;
    },
  };

  window.addEventListener("DOMContentLoaded", async () => {
    await loadDeploymentConfig();
    wireSettingsDialog();
    hookFileUploads();
    wireClassroomAndExportButtons();
    installBackendHooks();
  });
})();
