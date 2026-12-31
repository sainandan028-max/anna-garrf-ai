/* Anna GARRF AI — ACHARYA Dedicated Home Page, Workspace Router & Lifecycle Manager */
(() => {
  const VALID_VIEWS = new Set(["home", "reader", "teaching", "library"]);
  const STATE = {
    view: "home",
    prevView: "home",
    assistOpen: false,
    readerScrollTop: 0,
    lastPrepPct: null,
    lastPrepStage: "",
    lastPrepMeta: "",
    lastPrepError: false,
    prepVisible: false,
    uploadPhase: "idle", // idle | reading_local | uploading_backend | ready | error
    uploadFilename: "",
    uploadMsg: "",
    uploadError: "",
  };

  const g = (id) => document.getElementById(id);

  function parseHashView() {
    const raw = (window.location.hash || "").replace(/^#/, "").trim().toLowerCase();
    return VALID_VIEWS.has(raw) ? raw : "home";
  }

  function closePopovers() {
    if (typeof window.closeAllHdrMenus === "function") window.closeAllHdrMenus();
    g("voiceSettingsPop")?.classList.remove("on");
    g("ocToolsDrop")?.classList.remove("on");
  }

  function leaveCurrentView(nextView) {
    closePopovers();
    // Leaving active Document Reader: stop live speech and save scroll offset
    if (STATE.view === "reader" && nextView !== "reader") {
      const sc = g("scroll");
      if (sc) STATE.readerScrollTop = sc.scrollTop || 0;
      if (typeof window.stopSpeech === "function") {
        try {
          window.stopSpeech();
        } catch {}
      }
    }
    // If active classroom overlay is still open when navigating via AppNav, pause & preserve checkpoint cleanly
    const ov = g("ocOverlay");
    if (ov && ov.classList.contains("on")) {
      const ctrl = window.AnnaTeachingController;
      if (ctrl && ctrl.hasActiveLesson()) {
        if (ctrl.state === "speaking" || ctrl.state === "transitioning") {
          ctrl.pause();
        } else {
          ctrl.cancelAllAudio();
        }
        window.LectureLibrary?.updateCheckpoint?.(ctrl.lesson.lesson_id, {
          slide_index: ctrl.slideIdx,
          segment_index: ctrl.segmentIdx,
          elapsed_ms: window.OC?.elapsedMs || 0,
          status: "paused",
        });
      }
      if (window.PointerEngine) window.PointerEngine.clearHighlight();
      if (typeof window.ocExit === "function") {
        window.ocExit();
      } else {
        ov.classList.remove("on", "max", "video-mode", "hud-visible", "ng-teaching-compact");
      }
    }
  }

  function go(nextView, opts = {}) {
    const target = VALID_VIEWS.has(nextView) ? nextView : "home";
    const changed = target !== STATE.view || Boolean(opts.force);

    if (changed) {
      leaveCurrentView(target);
      STATE.prevView = STATE.view;
      STATE.view = target;
      document.body.dataset.appView = target;
      if (target === "reader") {
        document.body.dataset.readerAssist = STATE.assistOpen ? "open" : "closed";
      }
      if (!opts.fromHash && window.location.hash !== `#${target}`) {
        try {
          window.history[opts.replace ? "replaceState" : "pushState"]({ view: target }, "", `#${target}`);
        } catch {
          window.location.hash = target;
        }
      }
    }

    if (target === "home") {
      syncHome();
    } else if (target === "reader") {
      setTimeout(() => {
        const sc = g("scroll");
        if (sc && STATE.readerScrollTop > 0) sc.scrollTop = STATE.readerScrollTop;
        if (typeof window.syncContinuousPdfScale === "function") {
          try {
            window.syncContinuousPdfScale();
          } catch {}
        }
      }, 40);
    } else if (target === "teaching") {
      syncTeaching();
    } else if (target === "library") {
      if (window.LectureLibrary && typeof window.LectureLibrary.renderLibrary === "function") {
        window.LectureLibrary.renderLibrary();
      }
    }
    syncAllHeaders();
    return target;
  }

  function toggleReaderAssist(forceState) {
    STATE.assistOpen = typeof forceState === "boolean" ? forceState : !STATE.assistOpen;
    document.body.dataset.readerAssist = STATE.assistOpen ? "open" : "closed";
    const btn = g("readerAssistBtn");
    if (btn) {
      btn.setAttribute("aria-pressed", String(STATE.assistOpen));
      btn.classList.toggle("pri", STATE.assistOpen);
    }
    if (STATE.view === "reader" && typeof window.S?.pdf === "object" && window.S.pdf) {
      setTimeout(() => {
        try {
          if (typeof window.isContinuousPdfActive === "function" && window.isContinuousPdfActive()) {
            window.rerenderContinuousPdf?.();
          } else if (typeof window.showPage === "function") {
            window.showPage(window.S.page || 1);
          }
        } catch {}
      }, 60);
    }
  }

  function getAiSummary() {
    const bridge = window.AnnaNextGenBridge;
    const st = bridge?.getAiReadinessState?.() || "not_configured";
    const ns = bridge?.getState?.() || {};
    if (st === "connected") {
      return {
        state: st,
        ready: true,
        label: `Online API Ready (${ns.onlineProvider || "Provider"}${ns.onlineModel ? " · " + ns.onlineModel : ""})`,
        shortLabel: `Connected · ${ns.onlineProvider || "Online"}`,
        cls: "ready",
      };
    }
    if (st === "local_ready") {
      const prof = ns.localStatus?.model_profile || "Anna GARRF AI";
      return {
        state: st,
        ready: true,
        label: `Local AI Ready (${prof})`,
        shortLabel: `Local Ready · ${prof}`,
        cls: "ready",
      };
    }
    if (st === "testing") {
      return { state: st, ready: false, label: "Testing AI Connection…", shortLabel: "Testing…", cls: "warn" };
    }
    if (st === "connection_failed") {
      return {
        state: st,
        ready: false,
        label: `Connection Failed${ns.lastConnectionError ? " — " + ns.lastConnectionError : ""}`,
        shortLabel: "AI Connection Failed",
        cls: "err",
      };
    }
    if (st === "configured_untested") {
      return {
        state: st,
        ready: false,
        label: `Online API Entered (${ns.onlineProvider || "Provider"}) — Test Connection to verify`,
        shortLabel: "AI Not Tested",
        cls: "warn",
      };
    }
    if (st === "local_missing") {
      return {
        state: st,
        ready: false,
        label: "Local AI selected — Setup or model weights required (or switch to Online API)",
        shortLabel: "Local Setup Required",
        cls: "warn",
      };
    }
    return {
      state: "not_configured",
      ready: false,
      label: "AI not configured yet — required for AI Teaching (Document Reader & Library work without AI)",
      shortLabel: "AI Not Configured",
      cls: "idle",
    };
  }

  function syncAllHeaders() {
    const ai = getAiSummary();
    ["homeAiStatus", "teachAiPill", "libAiPill"].forEach((id) => {
      const el = g(id);
      if (!el) return;
      el.textContent = ai.shortLabel;
      el.className = `ws-ai-pill ${ai.cls}`;
    });
    const homeCfg = g("homeConfigureAiBtn");
    if (homeCfg) {
      homeCfg.classList.toggle("pri", !ai.ready);
    }
  }

  async function syncHome() {
    syncAllHeaders();
    const countEl = g("homeLibCount");
    if (countEl && window.LectureLibrary) {
      try {
        const list = await window.LectureLibrary.listAll();
        countEl.textContent = list.length === 1 ? "1 saved lecture" : list.length > 1 ? `${list.length} saved lectures` : "Browse saved lectures";
      } catch {
        countEl.textContent = "Browse saved lectures";
      }
    }
    const aiTag = g("homeTeachStatus");
    if (aiTag) {
      const ai = getAiSummary();
      aiTag.textContent = ai.ready ? "AI ready" : "Requires AI setup";
      aiTag.className = `home-card-note ${ai.ready ? "ok" : ""}`;
    }
  }

  function escHtml(s) {
    return String(s ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function syncTeaching() {
    const ai = getAiSummary();
    const bridge = window.AnnaNextGenBridge;
    const ns = bridge?.getState?.() || {};
    const hasDoc = Boolean(ns.activeDocId || (window.S && window.S.doc));
    const ctrl = window.AnnaTeachingController;
    const hasLesson = Boolean(ctrl && ctrl.hasActiveLesson());

    // Step 1: AI Readiness
    const s1 = g("teachAiStatusBox");
    if (s1) {
      s1.innerHTML = `<span class="ws-ai-dot ${ai.cls}"></span><span>${escHtml(ai.label)}</span>`;
    }
    const s1Btn = g("teachCfgAiBtn");
    if (s1Btn) {
      s1Btn.innerHTML = (window.ic ? window.ic("settings") + " " : "") + (ai.ready ? "Change AI Settings" : "Configure AI");
      s1Btn.classList.toggle("pri", !ai.ready);
    }

    // Step 2: Uploaded / Selected Document list + live upload status bar
    const upBar = g("teachUploadBar");
    const upText = g("teachUploadText");
    const upFill = g("teachUploadFill");
    const upRetry = g("teachUploadRetryBtn");
    if (upBar) {
      const showUp = STATE.uploadPhase !== "idle";
      upBar.style.display = showUp ? "flex" : "none";
      upBar.className = `ws-upload-bar ${STATE.uploadPhase}`;
      if (upText) {
        upText.textContent =
          STATE.uploadPhase === "error"
            ? (STATE.uploadError || "Upload failed. Please retry.")
            : (STATE.uploadMsg || (STATE.uploadFilename ? `Processing ${STATE.uploadFilename}…` : "Processing file…"));
      }
      if (upFill) {
        const busy = STATE.uploadPhase === "reading_local" || STATE.uploadPhase === "uploading_backend";
        upFill.parentElement.style.display = busy ? "block" : "none";
        upFill.classList.toggle("indeterminate", busy);
      }
      if (upRetry) {
        upRetry.style.display = STATE.uploadPhase === "error" && Boolean(ns.lastAttemptedFilename) ? "inline-flex" : "none";
      }
    }

    const rUpBar = g("readerUploadBar");
    const rUpText = g("readerUploadText");
    if (rUpBar) {
      const showR = STATE.uploadPhase === "reading_local" || STATE.uploadPhase === "uploading_backend" || STATE.uploadPhase === "error";
      rUpBar.style.display = showR ? "flex" : "none";
      rUpBar.className = `ws-upload-bar compact ${STATE.uploadPhase}`;
      if (rUpText) {
        rUpText.textContent =
          STATE.uploadPhase === "error"
            ? (STATE.uploadError || "Upload failed.")
            : (STATE.uploadMsg || "Loading document…");
      }
    }

    const docSel = g("teachDocSelect");
    const lib = Array.isArray(window.LIB) ? window.LIB : [];
    if (docSel) {
      if (!lib.length && !ns.activeFilename) {
        docSel.innerHTML = `<option value="">No material uploaded yet</option>`;
        docSel.disabled = true;
      } else {
        docSel.disabled = false;
        docSel.innerHTML = lib
          .map((d, i) => `<option value="${i}" ${i === window.LIBACT ? "selected" : ""}>${escHtml(d.name)} (${String(d.kind || "doc").toUpperCase()})</option>`)
          .join("");
      }
    }

    const docBanner = g("teachDocBanner");
    if (docBanner) {
      if (STATE.uploadPhase === "reading_local" || STATE.uploadPhase === "uploading_backend") {
        docBanner.innerHTML =
          `<div class="row" style="gap:8px;align-items:center">` +
          `<span class="ws-spin" aria-hidden="true"></span>` +
          `<b style="color:var(--acc-hover)">${escHtml(STATE.uploadFilename || "Document")}</b>` +
          `<span class="ng-art-pill draft">${STATE.uploadPhase === "reading_local" ? "Reading…" : "Uploading…"}</span>` +
          `</div>` +
          `<div class="note" style="margin-top:4px">${escHtml(STATE.uploadMsg || "Processing document — please wait…")}</div>`;
      } else if (STATE.uploadPhase === "error" && !hasDoc) {
        docBanner.innerHTML =
          `<div class="row" style="gap:8px;align-items:center">` +
          `<b style="color:#fca5a5">Upload Error${STATE.uploadFilename ? ": " + escHtml(STATE.uploadFilename) : ""}</b>` +
          `</div>` +
          `<div class="note" style="color:#fca5a5;margin-top:4px">${escHtml(STATE.uploadError || "Could not upload document.")}</div>`;
      } else if (!hasDoc) {
        docBanner.innerHTML = `<span class="note">Upload a PDF, PowerPoint (.pptx), or Word (.docx) file to prepare a lecture.</span>`;
      } else {
        const activeName = ns.activeFilename || (lib[window.LIBACT]?.name) || "Document";
        const kind = (lib[window.LIBACT]?.kind || window.S?.kind || "pdf").toLowerCase();
        const isPresPdf = kind === "pdf" && window.S?.detectedDocType === "presentation_pdf" && window.S?.pdfDocTypeOverride !== "ordinary_pdf";
        let typeLabel = "Ordinary PDF";
        let workflowNote = "Generates a new editable teaching presentation from this PDF while preserving original pages on the left.";
        if (kind === "pptx") {
          typeLabel = "Original PowerPoint (.pptx)";
          workflowNote = "Strictly preserves your original slide design, order, images, tables & charts on the left while preparing progressive board explanations on the right.";
        } else if (isPresPdf) {
          typeLabel = "Presentation-Style PDF";
          workflowNote = "Detected slide-style PDF pages. Teach existing slides as presented or generate a new structured PPTX.";
        } else if (kind === "docx") {
          typeLabel = "Word Document (.docx)";
          workflowNote = "Extracts structure and builds a clean teaching presentation.";
        }
        const badgeCls = kind === "pptx" ? "orig" : isPresPdf ? "draft" : "gen";
        const serverReady = Boolean(ns.activeDocId) && !ns.uploading;
        const statusPill = serverReady
          ? `<span class="ng-art-pill gen">Uploaded &amp; Ready</span>`
          : ns.uploading
          ? `<span class="ng-art-pill draft">Uploading to Server…</span>`
          : STATE.uploadPhase === "error"
          ? `<span class="ng-art-pill" style="border-color:#991b1b;color:#fca5a5">Server Upload Failed</span>`
          : `<span class="ng-art-pill draft">Loaded Locally</span>`;
        docBanner.innerHTML =
          `<div class="row" style="gap:8px;align-items:center;margin-bottom:4px">` +
          `<b style="color:var(--ink)">${escHtml(activeName)}</b>` +
          `<span class="ng-art-pill ${badgeCls}">${escHtml(typeLabel)}</span>` +
          statusPill +
          `</div>` +
          `<div class="note">${escHtml(workflowNote)}</div>` +
          (ns.lastUploadError ? `<div class="note" style="color:#fca5a5;margin-top:4px">${escHtml(ns.lastUploadError)}</div>` : "");
      }
    }

    // Step 3: Reveal Preferences only once a document is selected (or AI ready)
    const prefsCard = g("teachPrefsCard");
    if (prefsCard) {
      prefsCard.classList.toggle("ws-step-dim", !hasDoc);
    }

    // Sync Level & Theme & Custom Instructions inputs with authoritative bridge controls
    const tLvl = g("teachLevelSel");
    const mLvl = g("ngLevelSelect");
    if (tLvl && mLvl && tLvl.value !== mLvl.value) tLvl.value = mLvl.value;

    const tInstr = g("teachCustomInstr");
    const mInstr = g("ngCustomInstr");
    if (tInstr && mInstr && document.activeElement !== tInstr && tInstr.value !== mInstr.value) {
      tInstr.value = mInstr.value;
    }

    // Step 4: Prepare vs Start Teaching + Progress
    const prepBtn = g("teachPrepareBtn");
    const startBtn = g("teachStartBtn");
    const expBtn = g("teachExportPptxBtn");
    const studioBtn = g("teachStudioBtn");
    const canPrepare = hasDoc && ai.ready && !ns.uploading && Boolean(ns.activeDocId) && !STATE.prepVisible;
    if (prepBtn) prepBtn.disabled = !canPrepare;
    if (startBtn) startBtn.disabled = !hasLesson;
    if (expBtn) expBtn.disabled = !hasLesson;
    if (studioBtn) studioBtn.disabled = !hasLesson;

    const hintEl = g("teachNextStepHint");
    if (hintEl) {
      if (hasLesson) {
        hintEl.textContent = "Lecture ready! Click Start Teaching to enter the live classroom.";
        hintEl.style.color = "#86efac";
      } else if (STATE.uploadPhase === "reading_local" || STATE.uploadPhase === "uploading_backend" || ns.uploading) {
        hintEl.textContent = "Uploading & indexing your file — please wait…";
        hintEl.style.color = "var(--acc-hover)";
      } else if (STATE.uploadPhase === "error") {
        hintEl.textContent = "Upload issue in Step 2 — click Retry Upload or choose another file.";
        hintEl.style.color = "#fca5a5";
      } else if (!hasDoc) {
        hintEl.textContent = "Next step: Upload a PDF, PPTX, or DOCX in Step 2.";
        hintEl.style.color = "var(--ink-sec)";
      } else if (!ai.ready) {
        hintEl.textContent = "File uploaded! Next step: Click Configure AI in Step 1 (and Test Connection) to unlock Prepare Lecture.";
        hintEl.style.color = "#E8D3A5";
      } else if (!ns.activeDocId) {
        hintEl.textContent = "Syncing document to backend…";
        hintEl.style.color = "var(--acc-hover)";
      } else {
        hintEl.textContent = "Ready! Click Prepare Lecture to build your teaching plan.";
        hintEl.style.color = "#86efac";
      }
    }

    const readyCard = g("teachReadyBox");
    if (readyCard) {
      if (hasLesson) {
        const les = ctrl.lesson;
        readyCard.style.display = "block";
        readyCard.innerHTML =
          `<div class="row" style="justify-content:space-between;align-items:center;gap:8px">` +
          `<div><b style="color:#b7f0d4">${window.ic ? window.ic("check", "ico-ok") : "✓"} Lecture Ready: ${escHtml(les.lesson_title)}</b>` +
          `<div class="note">${les.slides.length} slides · ${escHtml(String(les.audience_level || "ug").toUpperCase())} · ${les.workflow === "pptx_teaching" ? "Preserved Original PPTX" : les.generation_mode === "ai_generated" ? "Generated Presentation" : "Structured Draft"}</div></div>` +
          `<span class="ng-art-pill gen">Saved to Library</span></div>`;
      } else {
        readyCard.style.display = "none";
      }
    }

    const pWrap = g("teachPrepWrap");
    if (pWrap) {
      pWrap.style.display = STATE.prepVisible ? "flex" : "none";
      if (STATE.prepVisible) {
        const ps = g("teachPrepStage");
        const pf = g("teachPrepFill");
        const pm = g("teachPrepMeta");
        const pr = g("teachRetryBtn");
        if (ps) {
          ps.textContent = STATE.lastPrepStage || "Preparing lecture…";
          ps.style.color = STATE.lastPrepError ? "#f87171" : "var(--acc-hover)";
        }
        if (pf) {
          if (STATE.lastPrepPct === null || STATE.lastPrepPct === undefined) {
            pf.classList.add("indeterminate");
            pf.style.width = "42%";
          } else {
            pf.classList.remove("indeterminate");
            pf.style.width = `${Math.max(0, Math.min(100, Number(STATE.lastPrepPct)))}%`;
          }
          pf.style.background = STATE.lastPrepError ? "#dc2626" : "var(--acc)";
        }
        if (pm) pm.textContent = STATE.lastPrepMeta || "";
        if (pr) pr.style.display = STATE.lastPrepError ? "" : "none";
      }
    }
  }

  function setUploadState(opts = {}) {
    if (opts.phase) STATE.uploadPhase = opts.phase;
    if (typeof opts.filename === "string") STATE.uploadFilename = opts.filename;
    if (typeof opts.msg === "string") STATE.uploadMsg = opts.msg;
    if (typeof opts.error === "string") STATE.uploadError = opts.error;
    syncTeaching();
    if (opts.advance && STATE.view === "teaching") {
      const ai = getAiSummary();
      const targetEl = !ai.ready ? g("teachAiCard") : g("teachPrefsCard");
      if (targetEl && typeof targetEl.scrollIntoView === "function") {
        setTimeout(() => {
          targetEl.scrollIntoView({ behavior: "smooth", block: "nearest" });
          targetEl.classList.add("ws-pulse");
          setTimeout(() => targetEl.classList.remove("ws-pulse"), 1400);
        }, 120);
      }
    }
  }

  function updatePrepProgress(visible, stageText = "", pct = null, metaText = "", isError = false) {
    STATE.prepVisible = Boolean(visible);
    STATE.lastPrepStage = stageText;
    STATE.lastPrepPct = pct;
    STATE.lastPrepMeta = metaText;
    STATE.lastPrepError = Boolean(isError);
    if (STATE.view === "teaching") syncTeaching();
  }

  function wireControls() {
    // Home cards
    g("homeCardReader")?.addEventListener("click", () => go("reader"));
    g("homeCardTeaching")?.addEventListener("click", () => go("teaching"));
    g("homeCardLibrary")?.addEventListener("click", () => go("library"));

    // Global Home buttons
    ["hdrHomeBtn", "teachHomeBtn", "libHomeBtn", "ocHomeBtn"].forEach((id) => {
      g(id)?.addEventListener("click", () => go("home"));
    });

    // Global Configure AI buttons
    ["homeConfigureAiBtn", "teachCfgAiBtn", "libConfigureAiBtn"].forEach((id) => {
      g(id)?.addEventListener("click", () => {
        const badge = g("aiModeBadge");
        if (badge) badge.click();
        else g("dlg")?.showModal();
      });
    });

    // Reader optional assist board toggle
    g("readerAssistBtn")?.addEventListener("click", () => toggleReaderAssist());

    // Teaching workspace actions
    g("teachUploadPdfBtn")?.addEventListener("click", () => g("file")?.click());
    g("teachUploadPptxBtn")?.addEventListener("click", () => g("presentationFiles")?.click());
    g("teachOpenLibBtn")?.addEventListener("click", () => go("library"));
    g("libPrepareNewBtn")?.addEventListener("click", () => go("teaching"));

    g("teachDocSelect")?.addEventListener("change", async (e) => {
      const idx = Number(e.target.value);
      if (idx >= 0 && window.LIB?.[idx] && typeof window.activateDoc === "function") {
        await window.activateDoc(idx, true, true);
        const fileObj = window.AnnaNextGenBridge?.getState?.()?.uploadedFiles?.get(window.LIB[idx].name);
        if (fileObj && typeof window.ngHandleUploadedBatch === "function") {
          await window.ngHandleUploadedBatch([fileObj], { source: "select" });
        }
        syncTeaching();
      }
    });

    g("teachLevelSel")?.addEventListener("change", (e) => {
      const ml = g("ngLevelSelect");
      if (ml) ml.value = e.target.value;
    });
    g("teachCustomInstr")?.addEventListener("input", (e) => {
      const mi = g("ngCustomInstr");
      if (mi) mi.value = e.target.value;
    });
    g("teachVoiceBtn")?.addEventListener("click", (e) => {
      e.stopPropagation();
      const pop = g("voiceSettingsPop");
      if (!pop) return;
      if (pop.classList.contains("on")) {
        pop.classList.remove("on");
        return;
      }
      const r = e.currentTarget.getBoundingClientRect();
      pop.classList.add("on");
      const popH = Math.min(440, pop.offsetHeight || 400);
      pop.style.top = `${Math.max(12, Math.min(window.innerHeight - popH - 12, r.top - popH - 8 > 12 ? r.top - popH - 8 : r.bottom + 8))}px`;
      pop.style.left = `${Math.max(12, Math.min(window.innerWidth - 340, r.left))}px`;
    });

    g("teachPrepareBtn")?.addEventListener("click", async () => {
      const level = g("teachLevelSel")?.value || "ug";
      const style = g("teachStyleSel")?.value || "indian";
      const depth = g("teachDepthSel")?.value || "standard";
      const theme = g("teachThemeSel")?.value || "garrf_institutional";
      const strategy = g("teachStrategySel")?.value || "fully_prepared";
      const custom_instructions = (g("teachCustomInstr")?.value || "").trim();
      const mi = g("ngCustomInstr");
      if (mi) mi.value = custom_instructions;
      const bridge = window.AnnaNextGenBridge;
      if (!bridge) return;
      try {
        const les = await bridge.generateLessonIfNeeded({
          level,
          style,
          depth,
          theme,
          preparation_strategy: strategy,
          custom_instructions,
        });
        if (les && window.AnnaTeachingController) {
          await window.AnnaTeachingController.loadLesson(les, bridge.getSessionId());
          window.toast?.("Lecture prepared! Click Start Teaching to enter the classroom.");
        }
      } catch (err) {
        window.toast?.("Preparation notice: " + err.message, 5000);
      } finally {
        syncTeaching();
      }
    });

    g("teachStartBtn")?.addEventListener("click", () => {
      const ctrl = window.AnnaTeachingController;
      if (!ctrl || !ctrl.hasActiveLesson()) return;
      if (typeof window.ngArmSpeech === "function") window.ngArmSpeech();
      ctrl.openClassroomAndStart(true);
    });

    g("teachCancelBtn")?.addEventListener("click", () => g("ngCancelPrepBtn")?.click());
    g("teachRetryBtn")?.addEventListener("click", () => g("teachPrepareBtn")?.click());
    g("teachUploadRetryBtn")?.addEventListener("click", () => {
      window.AnnaNextGenBridge?.retryLastUpload?.();
    });
    g("teachExportPptxBtn")?.addEventListener("click", () => {
      window.AnnaNextGenBridge?.downloadEditablePptx?.(g("teachThemeSel")?.value);
    });
    g("teachStudioBtn")?.addEventListener("click", () => g("btnStudio")?.click());

    // Teaching drag & drop zone
    const dz = g("teachDropZone");
    if (dz) {
      dz.addEventListener("dragover", (e) => {
        e.preventDefault();
        dz.classList.add("drag-over");
      });
      dz.addEventListener("dragleave", () => dz.classList.remove("drag-over"));
      dz.addEventListener("drop", async (e) => {
        e.preventDefault();
        dz.classList.remove("drag-over");
        const files = [...(e.dataTransfer?.files || [])];
        if (files.length && typeof window.handleIncomingFiles === "function") {
          await window.handleIncomingFiles(files, "teaching");
          syncTeaching();
        }
      });
    }

    // Re-sync teaching view when AI Setup dialog closes
    g("dlg")?.addEventListener("close", () => {
      syncAllHeaders();
      if (STATE.view === "home") syncHome();
      if (STATE.view === "teaching") syncTeaching();
    });

    // Save/Restore Module shortcuts in Library view
    g("libSaveModuleBtn")?.addEventListener("click", () => g("saveModuleBtn")?.click());
    g("libRestoreModuleBtn")?.addEventListener("click", () => g("restoreModuleFile")?.click());

    // Browser Back/Forward hash navigation
    window.addEventListener("popstate", () => {
      go(parseHashView(), { fromHash: true });
    });
    window.addEventListener("hashchange", () => {
      const hv = parseHashView();
      if (hv !== STATE.view) go(hv, { fromHash: true });
    });
  }

  window.AppNav = {
    go,
    getView: () => STATE.view,
    isReaderAssistOpen: () => STATE.assistOpen,
    toggleReaderAssist,
    setUploadState,
    updatePrepProgress,
    sync: () => {
      syncAllHeaders();
      if (STATE.view === "home") syncHome();
      else if (STATE.view === "teaching") syncTeaching();
    },
  };

  window.addEventListener("DOMContentLoaded", () => {
    wireControls();
    const initial = parseHashView();
    STATE.view = initial;
    document.body.dataset.appView = initial;
    document.body.dataset.readerAssist = "closed";
    go(initial, { force: true, replace: true, fromHash: true });
  });
})();
