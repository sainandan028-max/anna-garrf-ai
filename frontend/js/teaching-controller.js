/* Anna GARRF AI — Milestone 5 & 6 Continuous Teaching, Visual Fitting, Playback & Student Q&A */
(() => {
  const POSE_TO_ANNA_KEY = {
    welcome: "open",
    idle: "teach",
    speak: "teach",
    explain: "open",
    point: "point",
    emphasize: "open",
    listen: "listen",
    think: "listen",
    appreciate: "appreciate",
    wait: "listen",
  };

  function escHtml(s) {
    return String(s ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function renderChartSvg(chart, elementId = "chart-0") {
    if (!chart || !Array.isArray(chart.categories) || !chart.categories.length) return "";
    const vals = (chart.values || []).map((v) => Number(v) || 0);
    const maxV = Math.max(1, ...vals.map((v) => Math.abs(v)));
    const w = 360;
    const h = 158;
    const padL = 32;
    const padB = 32;
    const innerW = w - padL - 12;
    const innerH = h - padB - 18;
    const count = chart.categories.length;
    const step = innerW / Math.max(1, count);

    let shapes = "";
    if (chart.chart_type === "line") {
      const pts = vals
        .map((v, i) => {
          const x = padL + step * i + step / 2;
          const y = 16 + innerH - (Math.max(0, v) / maxV) * innerH;
          return `${x.toFixed(1)},${y.toFixed(1)}`;
        })
        .join(" ");
      shapes += `<polyline fill="none" stroke="#34d399" stroke-width="3" points="${pts}"/>`;
      vals.forEach((v, i) => {
        const x = padL + step * i + step / 2;
        const y = 16 + innerH - (Math.max(0, v) / maxV) * innerH;
        shapes += `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="4.5" fill="#fde047"/>`;
      });
    } else {
      const bw = Math.max(14, Math.min(44, step * 0.62));
      vals.forEach((v, i) => {
        const bh = (Math.max(0, v) / maxV) * innerH;
        const x = padL + step * i + (step - bw) / 2;
        const y = 16 + innerH - bh;
        shapes += `<rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${bw.toFixed(1)}" height="${bh.toFixed(1)}" rx="3" fill="${i % 2 === 0 ? "#10b981" : "#38bdf8"}"/>`;
        shapes += `<text x="${(x + bw / 2).toFixed(1)}" y="${Math.max(12, y - 4).toFixed(1)}" fill="#fde68a" font-size="10" text-anchor="middle">${escHtml(v)}</text>`;
      });
    }

    const labels = chart.categories
      .map((c, i) => {
        const x = padL + step * i + step / 2;
        return `<text x="${x.toFixed(1)}" y="${h - 8}" fill="#cbd5e1" font-size="10" text-anchor="middle">${escHtml(String(c).slice(0, 10))}</text>`;
      })
      .join("");

    return `
      <div class="ng-visual-card" data-el-id="${escHtml(elementId)}">
        <div class="ng-visual-title"><svg class="ico ico-gold"><use href="#i-chart"/></svg> ${escHtml(chart.title || chart.series_name || "Data Chart")}</div>
        <svg viewBox="0 0 ${w} ${h}" style="width:100%;max-height:175px;display:block">
          <line x1="${padL}" y1="16" x2="${padL}" y2="${16 + innerH}" stroke="#64748b" stroke-width="1"/>
          <line x1="${padL}" y1="${16 + innerH}" x2="${w - 8}" y2="${16 + innerH}" stroke="#64748b" stroke-width="1"/>
          ${shapes}
          ${labels}
        </svg>
      </div>`;
  }

  class AnnaTeachingController {
    constructor() {
      this.state = "idle"; // idle | document_loaded | preparing | ready | speaking | paused | stopped | listening | answering | transitioning | completed | error
      this.lesson = null;
      this.preparedSlides = [];
      this.slideIdx = 0;
      this.segmentIdx = 0;
      this.playToken = 0;
      this.renderToken = 0;
      this.activeAudio = null;
      this.advanceTimer = null;
      this.silentTimer = null;
      this.speechKeepAlive = null;
      this.prefetchCache = new Map();
      this._prefetchedVisualUrls = new Set();
      this._failedVisualUrls = new Set();
      this._isLoadingLesson = false;
      this.interruptedAt = null;
      this.lastStopCheckpoint = null;
      window.addEventListener("resize", () => this.fitBoardContent());
      window.addEventListener("DOMContentLoaded", () => this.cancelAllAudio());
      window.addEventListener("beforeunload", () => this.cancelAllAudio());
    }

    setWorkflowState(next, customLabel = "") {
      this._setState(next, customLabel);
    }

    _setState(next, customLabel = "") {
      this.state = next;
      const badge = document.getElementById("ocStatus");
      if (badge) {
        const labels = {
          idle: "Ready",
          document_loaded: "Document loaded — Read or Prepare AI",
          preparing: "Preparing lecture…",
          ready: "Lecture ready — press Start Teaching",
          speaking: document.getElementById("ocAutoPlay")?.checked ? "Teaching (Auto)…" : "Teaching Slide…",
          paused: "Paused (position saved)",
          stopped: "Stopped (checkpoint saved)",
          listening: "Listening to student question…",
          answering: "Answering student question…",
          transitioning: "Advancing to next slide…",
          completed: "Class finished",
          error: "Playback error — retry available",
        };
        badge.textContent = customLabel || labels[next] || next;
      }
      const icFn = window.ic || (() => "");
      const startBtn = document.getElementById("ocStart");
      if (startBtn) {
        if (next === "ready" || next === "stopped" || next === "completed" || next === "idle") {
          startBtn.innerHTML = next === "completed" ? icFn("repeat") + " Restart" : icFn("play") + " Start";
        } else if (next === "paused") {
          startBtn.innerHTML = icFn("repeat") + " Restart Slide";
        } else if (next === "speaking") {
          startBtn.innerHTML = icFn("volume") + " Replay Slide";
        }
      }
      const pauseBtn = document.getElementById("ocPause");
      if (pauseBtn) {
        pauseBtn.innerHTML = next === "paused" ? icFn("play") + " Resume" : icFn("pause") + " Pause";
        pauseBtn.disabled = !["speaking", "paused", "transitioning"].includes(next);
      }
      const stopBtn = document.getElementById("ocStopBtn");
      if (stopBtn) {
        stopBtn.disabled = !["speaking", "paused", "transitioning", "answering"].includes(next);
      }
      document.body.dataset.ngPlaybackState = next;
      if (typeof window.ngSyncMainPlaybackUI === "function") {
        window.ngSyncMainPlaybackUI(next, this.lesson);
      }
    }

    applyAvatarPose(poseName, isTalking, targetEl) {
      const semantic = poseName || (isTalking ? "speak" : "idle");
      const annaKey = POSE_TO_ANNA_KEY[semantic] || "teach";
      if (typeof window.setTeacherPose === "function") {
        window.setTeacherPose(annaKey);
      }
      if (typeof window.setTeacherState === "function") {
        const st = document.getElementById("ocTeacherStage");
        if (st && !st.classList.contains("walk-in") && !st.classList.contains("offscreen")) {
          if (semantic === "listen" || semantic === "think" || semantic === "wait") {
            window.setTeacherState("listening");
          } else {
            window.setTeacherState(isTalking ? "talking" : "idle");
          }
        }
      }
      if (targetEl && typeof window.moveTeacherToElement === "function") {
        window.moveTeacherToElement(targetEl, true);
      }
    }

    getSnapshot() {
      return {
        state: this.state,
        hasLesson: this.hasActiveLesson(),
        lessonId: this.lesson?.lesson_id || null,
        workflow: this.lesson?.workflow || null,
        slideIdx: this.slideIdx,
        segmentIdx: this.segmentIdx,
        totalSlides: this.lesson?.slides?.length || 0,
        autoAdvance: Boolean(document.getElementById("ocAutoPlay")?.checked),
        speed: Number(document.getElementById("rate")?.value || 1.0),
      };
    }

    cancelAllAudio() {
      this.playToken++;
      clearTimeout(this.advanceTimer);
      clearTimeout(this.silentTimer);
      clearInterval(this.speechKeepAlive);
      this.advanceTimer = null;
      this.silentTimer = null;
      this.speechKeepAlive = null;
      if (this.activeAudio) {
        try {
          this.activeAudio.pause();
          this.activeAudio = null;
        } catch {}
      }
      if ("speechSynthesis" in window) {
        try {
          speechSynthesis.cancel();
        } catch {}
      }
      if (typeof window.stopSpeech === "function") {
        window.speakTok = (window.speakTok || 0) + 1;
      }
      this.applyAvatarPose("idle", false, null);
    }

    hasActiveLesson() {
      return Boolean(this.lesson && Array.isArray(this.lesson.slides) && this.lesson.slides.length > 0);
    }

    clearTempCaches() {
      for (const p of this.prefetchCache.values()) {
        Promise.resolve(p).then((u) => {
          if (typeof u === "string" && u.startsWith("blob:")) {
            try { URL.revokeObjectURL(u); } catch {}
          }
        }).catch(() => {});
      }
      this.prefetchCache.clear();
      this._prefetchedVisualUrls.clear();
      this._failedVisualUrls.clear();
    }

    async loadLesson(lesson, sessionId, options = {}) {
      if (this._isLoadingLesson) return;
      this._isLoadingLesson = true;
      try {
        this.cancelAllAudio();
        this.clearTempCaches();
        this.lesson = lesson;
        this.sessionId = sessionId;
        this.slideIdx = options.startSlideIdx ? Math.max(0, Math.min(lesson.slides.length - 1, options.startSlideIdx)) : 0;
        this.segmentIdx = options.startSegmentIdx || 0;
        this.interruptedAt = null;
        this.lastStopCheckpoint = null;
        this._setState("preparing", "Preparing narration segments & validating visuals…");

      if (Array.isArray(options.preparedSlides) && options.preparedSlides.length) {
        this.preparedSlides = options.preparedSlides;
      } else {
        try {
          const speed = Number(document.getElementById("rate")?.value || 1.0);
          const res = await (window.ngApiFetch || fetch)("/api/teaching/prepare-narration", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              session_id: sessionId,
              lesson_id: lesson.lesson_id,
              speed,
            }),
          });
          if (res.ok) {
            const data = await res.json();
            this.preparedSlides = data.slides || [];
          } else {
            this.preparedSlides = [];
          }
        } catch {
          this.preparedSlides = [];
        }
      }

      this._syncLegacyOCSlides();
      await this._prefetchSlideVisuals(this.slideIdx);
      if (lesson.preparation_strategy === "fully_prepared") {
        const batch = [];
        for (let i = 1; i < Math.min(lesson.slides.length, 6); i++) {
          batch.push(this._prefetchSlideVisuals(i));
        }
        await Promise.allSettled(batch);
      }
      if (window.LectureLibrary && !options.skipLibrarySave) {
        window.LectureLibrary.saveFromLesson(lesson, this.preparedSlides).catch(() => {});
      }
      this._setState("ready");
      } finally {
        this._isLoadingLesson = false;
      }
    }

    _syncSlideSelector() {
      const sel = document.getElementById("ocSlideSel");
      if (!sel || !this.hasActiveLesson()) return;
      sel.innerHTML = this.lesson.slides
        .map((sl, i) => `<option value="${i}">Slide ${i + 1}: ${escHtml(String(sl.title || "Untitled").slice(0, 42))}</option>`)
        .join("");
      sel.value = String(this.slideIdx);
    }

    _syncLegacyOCSlides() {
      if (!window.OC || !this.lesson) return;
      window.OC.slides = this.lesson.slides.map((sl) => ({
        title: sl.title,
        meta: `${sl.layout_type.replace(/_/g, " ")} · Pages ${(sl.source_refs || [1]).join(", ")}`,
        bullets: sl.visible_bullets || [],
        narration: sl.teacher_narration || "",
        insight: sl.practical_example || "",
        tip: sl.understanding_question || "",
        page: (sl.source_refs && sl.source_refs[0]) || 1,
        _styled: true,
        _ngSlide: sl,
      }));
      window.OC.idx = this.slideIdx;
      window.OC.indianStyle = this.lesson.teaching_style !== "international";
      this._syncSlideSelector();
    }

    async _prefetchSlideVisuals(idx) {
      if (!this.hasActiveLesson() || idx < 0 || idx >= this.lesson.slides.length) return;
      const sl = this.lesson.slides[idx];
      if (sl.slide_render_url) {
        const full = typeof window.AnnaNextGenBridge?.apiUrl === "function" && !/^https?:|^data:/.test(sl.slide_render_url)
          ? window.AnnaNextGenBridge.apiUrl(sl.slide_render_url)
          : sl.slide_render_url;
        if (!this._prefetchedVisualUrls.has(full) && !this._failedVisualUrls.has(full)) {
          await new Promise((res) => {
            const im = new Image();
            im.onload = () => {
              this._prefetchedVisualUrls.add(full);
              res(true);
            };
            im.onerror = () => {
              this._failedVisualUrls.add(full);
              res(false);
            };
            im.src = full;
            setTimeout(() => res(false), 1800);
          });
        }
      }
      if (typeof window.ngResolveVisualAsset !== "function") return;
      for (const ve of sl.visual_elements || []) {
        if (ve.kind === "image" && !ve.data_url) {
          await window.ngResolveVisualAsset(sl, ve).catch(() => null);
        }
      }
    }

    async _resolveSlideVisuals(sl) {
      const resolved = new Map();
      const imgEls = (sl.visual_elements || []).filter((ve) => ve.kind === "image");
      for (const ve of imgEls) {
        let src = ve.data_url || ve.asset_url || "";
        if (typeof window.ngResolveVisualAsset === "function") {
          try {
            const best = await window.ngResolveVisualAsset(sl, ve);
            if (best) src = best;
          } catch {}
        }
        if (src) {
          ve.data_url = src;
          resolved.set(ve.element_id, src);
        }
      }
      return resolved;
    }

    fitBoardContent() {
      const board = document.getElementById("ocBoard");
      const ov = document.getElementById("ocOverlay");
      if (!board || !ov || !ov.classList.contains("on")) return;

      board.classList.remove("ng-fit-compact", "ng-fit-ultra");
      const drawCv = document.getElementById("ocDrawCv");
      if (drawCv) {
        drawCv.width = 0;
        drawCv.height = 0;
      }
      const frames = [...board.querySelectorAll(".ng-img-frame")];
      const svgs = [...board.querySelectorAll(".ng-visual-card svg")];
      const resetFrames = (vh) => {
        frames.forEach((fr) => {
          fr.style.maxHeight = vh ? `${vh}px` : "";
        });
      };
      const resetSvgs = (vh) => {
        svgs.forEach((sv) => {
          sv.style.maxHeight = vh ? `${vh}px` : "175px";
        });
      };
      resetFrames(null);
      resetSvgs(null);

      // Reserve clear right lane so Prof. Anna never overlaps slide text or visuals
      const teacher = document.getElementById("ocTeacherStage");
      const mainEl = document.getElementById("ocMain");
      if (teacher && teacher.offsetParent !== null) {
        const tw = Math.ceil(teacher.getBoundingClientRect().width || 228);
        const minPad = mainEl && !mainEl.classList.contains("no-src") ? Math.max(210, tw + 12) : Math.max(255, tw + 18);
        board.style.paddingRight = `${minPad}px`;
      }

      const availH = board.clientHeight;
      if (!availH || availH < 220) return;

      const pptxFrame = board.querySelector(".ng-pptx-frame");
      if (pptxFrame) {
        const usedH =
          (document.getElementById("ocSlideTitle")?.offsetHeight || 36) +
          (document.getElementById("ocSlideMeta")?.offsetHeight || 18) +
          (document.getElementById("ocEnrichBox")?.offsetHeight || 0) +
          (document.getElementById("ocTipBox")?.offsetHeight || 0) +
          (board.querySelector(".oc-interact-row")?.offsetHeight || 42) +
          78;
        const maxSlideH = Math.max(220, availH - usedH);
        pptxFrame.style.maxHeight = `${maxSlideH}px`;
        const pptxImg = pptxFrame.querySelector("img.ng-pptx-slide-img");
        if (pptxImg) pptxImg.style.maxHeight = `${maxSlideH - 8}px`;
      }

      // Step 1: Constrain figure/chart frames proportionally so aspect ratio holds without overflow
      if (!pptxFrame && board.scrollHeight > availH + 2 && (frames.length || svgs.length)) {
        const imgTargetH = Math.max(155, Math.floor(availH * (frames.length > 1 ? 0.24 : 0.42)));
        resetFrames(imgTargetH);
        resetSvgs(Math.max(120, Math.floor(availH * 0.28)));
      }
      // Step 2: Mildly compact board spacing if needed
      if (board.scrollHeight > availH + 2) {
        board.classList.add("ng-fit-compact");
        if (!pptxFrame && frames.length) {
          resetFrames(Math.max(135, Math.floor(availH * (frames.length > 1 ? 0.21 : 0.36))));
        }
        if (svgs.length) {
          resetSvgs(Math.max(105, Math.floor(availH * 0.24)));
        }
      }
      // Step 3: Extra compact threshold for dense research tables/equations (never unreadable < 14px)
      if (board.scrollHeight > availH + 2) {
        board.classList.add("ng-fit-ultra");
        if (!pptxFrame && frames.length) {
          resetFrames(Math.max(120, Math.floor(availH * 0.30)));
        }
        if (svgs.length) {
          resetSvgs(Math.max(95, Math.floor(availH * 0.20)));
        }
      }

      if (drawCv) {
        drawCv.width = Math.max(board.clientWidth, board.scrollWidth);
        drawCv.height = Math.max(board.clientHeight, board.scrollHeight);
      }
      if (window.PointerEngine) window.PointerEngine.reposition();
    }

    async openClassroomAndStart(startTeaching = true) {
      if (!this.hasActiveLesson()) return;
      const ov = document.getElementById("ocOverlay");
      if (!ov) return;
      this._syncLegacyOCSlides();
      const auto = document.getElementById("ocAutoPlay");
      if (auto) auto.checked = true;
      if (typeof window.ocSyncAutoUI === "function") window.ocSyncAutoUI();

      document.getElementById("ocPaperTitle").textContent = this.lesson.lesson_title || "Anna GARRF AI Classroom";
      document.getElementById("ocPaperMeta").textContent =
        `${this.lesson.slides.length} Slides · Theme: ${this.lesson.theme} · ${this.lesson.workflow === "pptx_teaching" ? "PPTX Flow" : "AI Lesson"}`;
      const sb = document.getElementById("ocStyleBadge");
      if (sb) {
        const isIndian = this.lesson.teaching_style !== "international";
        sb.className = isIndian ? "indian" : "foreign";
        sb.textContent = isIndian ? "Indian Classroom Style" : "International Academic Style";
      }
      const mb = document.getElementById("ocModelUsedBadge");
      if (mb && typeof window.activeAiLabel === "function") {
        mb.textContent = window.activeAiLabel();
      }
      if (window.OC) {
        window.OC.startTime = Date.now();
        window.OC.paused = !startTeaching;
        window.OC.targetMinutes = this.lesson.estimated_duration_minutes || 20;
        // Default to showing the ACTUAL original presentation / source PDF on the LEFT surface
        const hasSourceDoc = Boolean(window.S && (window.S.pdf || window.S.kind === "pptx" || window.S.kind === "docx" || Object.keys(window.S.imgPages || {}).length));
        if (hasSourceDoc) {
          window.OC.showSrc = true;
          document.getElementById("ocMain")?.classList.remove("no-src");
          const sb = document.getElementById("ocSourceBtn");
          if (sb && window.ic) sb.innerHTML = window.ic("file") + " Hide Source";
        }
        if (typeof window.startClassTimer === "function") window.startClassTimer();
        if (typeof window.ocSyncDocSel === "function") window.ocSyncDocSel();
      }
      ov.classList.add("on");
      if (typeof window.triggerTeacherEntrance === "function") {
        window.triggerTeacherEntrance();
      }
      await this.renderCurrentSlide();
      if (startTeaching) {
        if (typeof window.ngArmSpeech === "function") window.ngArmSpeech();
        const startToken = this.playToken;
        setTimeout(() => {
          if (startToken === this.playToken) {
            this.playFrom(this.slideIdx, 0);
          }
        }, 900);
      } else {
        this._setState("ready");
      }
    }

    async renderCurrentSlide() {
      if (!this.hasActiveLesson()) return;
      const myRender = ++this.renderToken;
      const sl = this.lesson.slides[this.slideIdx];
      if (!sl) return;
      if (window.OC) {
        window.OC.idx = this.slideIdx;
        if (sl.source_refs && sl.source_refs.length) {
          window.OC.page = sl.source_refs[0];
          if (window.OC.showSrc && typeof window.ocRenderPage === "function") {
            window.ocRenderPage(window.OC.page);
          }
        }
      }
      if (window.PointerEngine) window.PointerEngine.clearHighlight();

      const resolvedImages = await this._resolveSlideVisuals(sl);
      if (myRender !== this.renderToken) return;

      const total = this.lesson.slides.length;
      const sid = sl.slide_id || `sl_${this.slideIdx + 1}`;
      const sel = document.getElementById("ocSlideSel");
      if (sel && sel.options.length === total) {
        sel.value = String(this.slideIdx);
      } else {
        this._syncSlideSelector();
      }
      if (this.lesson.workflow === "pptx_teaching" && window.S?.kind === "pptx" && typeof window.showPage === "function") {
        const refPage = (sl.source_refs && sl.source_refs[0]) || sl.slide_number || this.slideIdx + 1;
        if (window.S.page !== refPage) {
          window.showPage(refPage);
        }
      }
      const titleEl = document.getElementById("ocSlideTitle");
      if (titleEl) {
        titleEl.textContent = sl.title;
        titleEl.setAttribute("data-el-id", `${sid}_heading`);
      }
      const metaEl = document.getElementById("ocSlideMeta");
      if (metaEl) {
        const refLabel = this.lesson.workflow === "pptx_teaching"
          ? `Original Slide ${(sl.source_refs && sl.source_refs[0]) || sl.slide_number || this.slideIdx + 1}`
          : `PDF Refs p.${(sl.source_refs || [1]).join(", ")}`;
        metaEl.textContent = `${sl.layout_type.replace(/_/g, " ")} · ${refLabel} · Slide ${this.slideIdx + 1}/${total}`;
      }
      const idxEl = document.getElementById("ocIdx");
      if (idxEl) idxEl.textContent = `Slide ${this.slideIdx + 1}/${total}`;
      const bar = document.getElementById("ocBarFill");
      if (bar) bar.style.width = `${((this.slideIdx + 1) / total) * 100}%`;

      const wrap = document.getElementById("ocBoardWrap");
      if (wrap && this.lesson.theme === "dark_classroom") {
        wrap.className = "theme-dark";
      } else if (wrap && this.lesson.theme === "minimal_professional") {
        wrap.className = "theme-light";
      } else if (wrap) {
        wrap.className = "";
      }

      const apiUrlFn = window.AnnaNextGenBridge?.apiUrl || ((u) => u);
      const slideNum = (sl.source_refs && sl.source_refs[0]) || sl.slide_number || this.slideIdx + 1;
      const clientPptxImg = window.S?.pptxSlideRenders?.[slideNum] || "";
      const originalSlideUrl = sl.preserved_original && (sl.slide_render_url || clientPptxImg)
        ? (sl.slide_render_url && !/^https?:|^data:/.test(sl.slide_render_url) ? apiUrlFn(sl.slide_render_url) : (sl.slide_render_url || clientPptxImg))
        : "";

      const leftShown = !document.getElementById("ocMain")?.classList.contains("no-src");
      const bodyEl = document.getElementById("ocSlideBody");
      if (bodyEl) {
        if (originalSlideUrl && this.lesson.workflow === "pptx_teaching" && !leftShown) {
          bodyEl.innerHTML =
            `<div class="ng-pptx-stage" data-el-id="pptx-slide-stage">` +
            `<div class="ng-img-frame ng-pptx-frame">` +
            `<img class="ng-board-img ng-pptx-slide-img" data-el-id="pptx-slide-stage" src="${escHtml(originalSlideUrl)}" alt="${escHtml(sl.title || `Slide ${this.slideIdx + 1}`)}">` +
            `</div>` +
            `</div>` +
            `<div id="ngBoardStream" class="ng-board-stream" aria-live="polite"></div>`;
        } else if (this.lesson.workflow === "pptx_teaching" && leftShown) {
          // Left shows the ACTUAL original PPTX slide; Right green blackboard is dedicated to progressive teaching notes & conceptual cards
          const keyBullets = (sl.visible_bullets || [])
            .slice(0, 4)
            .map((b, i) => `<li data-b="${i}" data-el-id="${escHtml(`${sid}_b${i + 1}`)}">${escHtml(b)}</li>`)
            .join("");
          bodyEl.innerHTML =
            `<div id="ngBoardStream" class="ng-board-stream" aria-live="polite"></div>` +
            `<div class="slide-grid" id="ngSlideStaticGrid"><div><ul>${keyBullets}</ul></div></div>`;
          if (typeof window.renderMathIn === "function") {
            window.renderMathIn(bodyEl);
          }
        } else {
          const bulletsHtml = (sl.visible_bullets || [])
            .map((b, i) => `<li data-b="${i}" data-el-id="${escHtml(`${sid}_b${i + 1}`)}">${escHtml(b)}</li>`)
            .join("");

          let visualsHtml = "";
          (sl.visual_elements || []).forEach((ve, i) => {
            const id = ve.element_id || `ve-${i}`;
            if (ve.kind === "equation") {
              visualsHtml += `<div class="ng-visual-card ng-eq-card" data-el-id="${escHtml(id)}"><div class="ng-visual-title"><svg class="ico ico-gold"><use href="#i-sigma"/></svg> ${escHtml(ve.title || "Equation")}</div><div class="ng-eq-math">${escHtml(ve.content)}</div></div>`;
            } else if (ve.kind === "table" && ve.rows && ve.rows.length) {
              const rowsHtml = ve.rows
                .map((r, rIdx) => `<tr>${r.map((c) => (rIdx === 0 ? `<th>${escHtml(c)}</th>` : `<td>${escHtml(c)}</td>`)).join("")}</tr>`)
                .join("");
              visualsHtml += `<div class="ng-visual-card" data-el-id="${escHtml(id)}"><div class="ng-visual-title"><svg class="ico ico-gold"><use href="#i-table"/></svg> ${escHtml(ve.title || "Table")}</div><table class="ng-table">${rowsHtml}</table></div>`;
            } else if (ve.kind === "image") {
              const rawSrc = resolvedImages.get(id) || ve.data_url || ve.asset_url || "";
              const imgSrc = rawSrc && !this._failedVisualUrls.has(rawSrc) ? rawSrc : "";
              const cap = ve.caption || ve.title || `Source Visual (p./Slide ${ve.page_or_slide || (sl.source_refs && sl.source_refs[0]) || 1})`;
              if (imgSrc) {
                visualsHtml += `<div class="ng-visual-card ng-img-card" data-el-id="${escHtml(id)}"><div class="ng-visual-title"><svg class="ico ico-gold"><use href="#i-image"/></svg> ${escHtml(cap)}</div><div class="ng-img-frame"><img class="ng-board-img" src="${escHtml(imgSrc)}" data-el-id="${escHtml(id)}" alt="${escHtml(cap)}"></div></div>`;
              } else {
                visualsHtml += `<div class="ng-visual-card" data-el-id="${escHtml(id)}"><div class="ng-visual-title"><svg class="ico ico-gold"><use href="#i-image"/></svg> ${escHtml(cap)}</div><div style="font-size:12.5px;color:#cbd5e1">Visual asset not cached after restart (p./Slide ${escHtml(ve.page_or_slide || (sl.source_refs && sl.source_refs[0]) || 1)}). Re-attach source file to display image; lecture notes still replay normally.</div></div>`;
              }
            }
          });

          if (sl.diagram_nodes && sl.diagram_nodes.length) {
            const nodes = sl.diagram_nodes
              .map((n, i) => `<span class="ng-flow-node" data-el-id="node-${i}">${escHtml(n)}</span>${i < sl.diagram_nodes.length - 1 ? '<span class="ng-flow-arrow">→</span>' : ""}`)
              .join("");
            visualsHtml += `<div class="ng-visual-card" data-el-id="${escHtml(`${sid}_diag1`)}"><div class="ng-visual-title"><svg class="ico ico-gold"><use href="#i-flow"/></svg> Concept Flow</div><div class="ng-flow-row">${nodes}</div></div>`;
          }

          if (sl.chart_spec) {
            visualsHtml += renderChartSvg(sl.chart_spec, `${sid}_chart_0`);
          }

          if (!visualsHtml && sl.equations && sl.equations.length) {
            visualsHtml += sl.equations
              .map((eq, i) => `<div class="ng-visual-card ng-eq-card" data-el-id="${escHtml(`${sid}_eq${i + 1}`)}"><div class="ng-visual-title"><svg class="ico ico-gold"><use href="#i-sigma"/></svg> Equation ${i + 1}</div><div class="ng-eq-math">${escHtml(eq)}</div></div>`)
              .join("");
          }

          bodyEl.innerHTML =
            `<div id="ngBoardStream" class="ng-board-stream" aria-live="polite"></div>` +
            `<div class="slide-grid${visualsHtml ? " has-img" : ""}" id="ngSlideStaticGrid">` +
            `<div><ul>${bulletsHtml}</ul></div>` +
            (visualsHtml ? `<div class="ng-visual-col">${visualsHtml}</div>` : "") +
            `</div>`;

          if (typeof window.renderMathIn === "function") {
            window.renderMathIn(bodyEl);
          }
        }

        const domImgs = [...bodyEl.querySelectorAll("img.ng-board-img")];
        if (domImgs.length) {
          await Promise.all(
            domImgs.map(
              (im) =>
                new Promise((res) => {
                  if (im.complete) return res();
                  const done = () => res();
                  im.addEventListener("load", done, { once: true });
                  im.addEventListener("error", () => {
                    if (im.src) this._failedVisualUrls.add(im.src);
                    const card = im.closest(".ng-img-frame");
                    if (card) {
                      card.innerHTML = '<div style="padding:10px;color:#cbd5e1;font-size:12px">Source image unavailable after restart — re-attach file or use Show Source.</div>';
                    }
                    res();
                  }, { once: true });
                  setTimeout(res, 1800);
                })
            )
          );
        }
      }

      const enrichEl = document.getElementById("ocEnrichBox");
      if (enrichEl) {
        if (sl.practical_example) {
          enrichEl.style.display = "block";
          enrichEl.setAttribute("data-el-id", `${sid}_ex1`);
          enrichEl.innerHTML = `<b><svg class="ico ico-gold"><use href="#i-globe"/></svg> Practical Application:</b> ${escHtml(sl.practical_example)}`;
        } else {
          enrichEl.style.display = "none";
        }
      }

      const tipEl = document.getElementById("ocTipBox");
      if (tipEl) {
        if (sl.understanding_question) {
          tipEl.style.display = "block";
          tipEl.setAttribute("data-el-id", "quiz-box");
          tipEl.innerHTML = `<b><svg class="ico ico-gold"><use href="#i-help"/></svg> Check Yourself:</b> ${escHtml(sl.understanding_question)}`;
        } else {
          tipEl.style.display = "none";
        }
      }

      this.fitBoardContent();
      this._prefetchSlideVisuals(this.slideIdx + 1);
    }

    _getSegmentsForSlide(idx) {
      const prep = this.preparedSlides[idx];
      if (prep && Array.isArray(prep.segments) && prep.segments.length) return prep.segments;
      const sl = this.lesson.slides[idx];
      if (!sl) return [];
      const fallbackText = sl.teacher_narration || sl.title;
      return [
        {
          segment_id: `${sl.slide_id}_seg_1`,
          segment_index: 0,
          raw_text: fallbackText,
          spoken_text: fallbackText,
          estimated_duration_ms: 2800,
          pause_ms: 250,
          target_element_id: `${sl.slide_id}_heading`,
          pose: "explain",
        },
      ];
    }

    async _prefetchKokoro(text) {
      const useNeural = document.getElementById("useNeuralLive")?.checked;
      if (!useNeural || typeof window.getKokoro !== "function") return null;
      if (this.prefetchCache.has(text)) return this.prefetchCache.get(text);
      const promise = (async () => {
        try {
          const tts = await window.getKokoro(() => {});
          const gVal = document.getElementById("gender")?.value || "F";
          const aVal = document.getElementById("accent")?.value || "IN";
          const v = gVal === "M" ? (aVal === "GB" ? "bm_george" : "am_michael") : aVal === "GB" ? "bf_emma" : "af_heart";
          const audio = await tts.generate(text, { voice: v });
          return URL.createObjectURL(audio.toBlob());
        } catch {
          return null;
        }
      })();
      this.prefetchCache.set(text, promise);
      return promise;
    }

    async _speakOneText(spokenText, estMs, myToken) {
      if (typeof window.ngCanSpeakNow === "function" && !window.ngCanSpeakNow()) {
        this.cancelAllAudio();
        return;
      }
      const rate = Number(document.getElementById("rate")?.value || 1.0);
      const useStudio = Boolean(document.getElementById("useStudioNeural")?.checked);
      const useNeural = Boolean(document.getElementById("useNeuralLive")?.checked);

      // 1) Recommended Default: Studio Neural Voice (en-IN-PrabhatNeural / en-IN-NeerjaExpressiveNeural via /api/tts)
      if (useStudio && typeof window.ngFetchStudioTtsUrl === "function") {
        const sUrl = await window.ngFetchStudioTtsUrl(spokenText, { timeoutMs: 10000 });
        if (myToken !== this.playToken) return;
        if (sUrl) {
          await new Promise((resolve) => {
            const audio = new Audio(sUrl);
            this.activeAudio = audio;
            audio.playbackRate = rate;
            const safety = setTimeout(() => {
              if (this.activeAudio === audio) this.activeAudio = null;
              resolve();
            }, Math.max(4000, Math.min(35000, Math.round((estMs / Math.max(0.5, rate)) + 4500))));
            audio.onended = () => {
              clearTimeout(safety);
              if (this.activeAudio === audio) this.activeAudio = null;
              resolve();
            };
            audio.onerror = () => {
              clearTimeout(safety);
              if (this.activeAudio === audio) this.activeAudio = null;
              resolve();
            };
            audio.play().catch(() => {
              clearTimeout(safety);
              resolve();
            });
          });
          return;
        }
      }

      if (useNeural && typeof window.getKokoro === "function") {
        const blobUrl = await this._prefetchKokoro(spokenText);
        if (myToken !== this.playToken) return;
        if (blobUrl) {
          await new Promise((resolve) => {
            const audio = new Audio(blobUrl);
            this.activeAudio = audio;
            audio.playbackRate = rate;
            audio.onended = () => {
              if (this.activeAudio === audio) this.activeAudio = null;
              resolve();
            };
            audio.onerror = () => resolve();
            audio.play().catch(() => resolve());
          });
          return;
        }
      }

      if ("speechSynthesis" in window) {
        const allVoices = speechSynthesis.getVoices();
        if (allVoices && allVoices.length > 0) {
          await new Promise((resolve) => {
            let settled = false;
            const finish = () => {
              if (settled) return;
              settled = true;
              clearInterval(this.speechKeepAlive);
              this.speechKeepAlive = null;
              resolve();
            };
            const u = new SpeechSynthesisUtterance(spokenText);
            u.rate = rate;
            const pickedVoice =
              typeof window.getSelectedVoiceObj === "function"
                ? window.getSelectedVoiceObj()
                : (Array.isArray(window.voices) ? window.voices[Number(document.getElementById("voice")?.value ?? -1)] : null);
            if (pickedVoice) {
              u.voice = pickedVoice;
              u.lang = pickedVoice.lang;
            } else {
              const acc = document.getElementById("accent")?.value || "IN";
              u.lang = ({ IN: "en-IN", SG: "en-SG", US: "en-US", GB: "en-GB" })[acc] || "en-IN";
            }
            const safetyMs = Math.max(3000, Math.min(24000, Math.round((estMs / Math.max(0.5, rate)) + 2500)));
            const safety = setTimeout(() => finish(), safetyMs);
            clearInterval(this.speechKeepAlive);
            this.speechKeepAlive = setInterval(() => {
              if (myToken !== this.playToken) {
                clearInterval(this.speechKeepAlive);
                return;
              }
              if (speechSynthesis.speaking && !speechSynthesis.paused) {
                speechSynthesis.pause();
                speechSynthesis.resume();
              }
            }, 11000);
            u.onend = () => {
              clearTimeout(safety);
              finish();
            };
            u.onerror = () => {
              clearTimeout(safety);
              finish();
            };
            speechSynthesis.speak(u);
          });
          return;
        }
      }

      await new Promise((resolve) => {
        const waitMs = Math.min(1600, Math.max(420, (estMs * 0.28) / Math.max(0.5, rate)));
        this.silentTimer = setTimeout(resolve, waitMs);
      });
    }

    async _persistCheckpoint(status) {
      if (!this.lesson || !this.sessionId) return;
      try {
        await (window.ngApiFetch || fetch)(`/api/sessions/${encodeURIComponent(this.sessionId)}/playback`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            session_id: this.sessionId,
            lesson_id: this.lesson.lesson_id,
            status,
            slide_index: this.slideIdx,
            segment_index: this.segmentIdx,
            speed: Number(document.getElementById("rate")?.value || 1.0),
          }),
        });
      } catch {}
    }

    async playFrom(slideIndex, segmentIndex = 0) {
      if (!this.hasActiveLesson()) return;
      this.cancelAllAudio();
      const myToken = ++this.playToken;

      this.slideIdx = Math.max(0, Math.min(this.lesson.slides.length - 1, slideIndex));
      this.segmentIdx = Math.max(0, segmentIndex);
      if (window.OC) window.OC.paused = false;
      this._setState("speaking");
      await this.renderCurrentSlide();
      if (myToken !== this.playToken || this.state === "paused") return;

      const segments = this._getSegmentsForSlide(this.slideIdx);
      const streamEl = document.getElementById("ngBoardStream");
      const staticGrid = document.getElementById("ngSlideStaticGrid");
      const hasProgressiveNotes = segments.some((sg) => (sg.board_note || "").trim().length > 0);
      if (streamEl && hasProgressiveNotes) {
        streamEl.innerHTML = "";
        // Dim/hide static slide bullet duplicate while progressive chalkboard notes teach the concept
        if (staticGrid) {
          staticGrid.classList.add("ng-visual-only");
        }
        const enrichEl = document.getElementById("ocEnrichBox");
        const tipEl = document.getElementById("ocTipBox");
        if (enrichEl && segmentIndex === 0) enrichEl.style.display = "none";
        if (tipEl && segmentIndex === 0) tipEl.style.display = "none";
        // When resuming mid-slide (Pause/Stop/Q&A), keep previously written board notes visible
        for (let prev = 0; prev < this.segmentIdx; prev++) {
          const pSeg = segments[prev];
          if (!pSeg || !(pSeg.board_note || "").trim()) continue;
          const pLine = document.createElement("div");
          const pAct = pSeg.board_action || "write_note";
          pLine.className = `ng-chalk-line ng-chalk-${pAct}`;
          pLine.dataset.segIdx = String(prev);
          const pTag =
            pAct === "equation_step" ? "Equation: "
            : pAct === "example" ? "Example: "
            : pAct === "diagram" ? "Visual: "
            : pAct === "heading" ? ""
            : "";
          pLine.textContent = pTag + pSeg.board_note.trim();
          streamEl.appendChild(pLine);
          if (typeof window.renderMathIn === "function") window.renderMathIn(pLine);
        }
      }

      for (let i = this.segmentIdx; i < segments.length; i++) {
        if (myToken !== this.playToken || this.state === "paused") return;
        this.segmentIdx = i;
        const seg = segments[i];

        // Progressive chalkboard note reveal synchronized with THIS segment's narration
        if (streamEl && hasProgressiveNotes && (seg.board_note || "").trim()) {
          streamEl.querySelectorAll(".ng-chalk-line.active").forEach((n) => n.classList.remove("active"));
          let line = streamEl.querySelector(`.ng-chalk-line[data-seg-idx="${i}"]`);
          if (!line) {
            line = document.createElement("div");
            const act = seg.board_action || "write_note";
            line.className = `ng-chalk-line ng-chalk-${act} active`;
            line.dataset.segIdx = String(i);
            const tag =
              act === "equation_step" ? "Equation: "
              : act === "example" ? "Example: "
              : act === "diagram" ? "Visual: "
              : act === "heading" ? ""
              : "";
            line.textContent = tag + seg.board_note.trim();
            streamEl.appendChild(line);
            if (typeof window.renderMathIn === "function") window.renderMathIn(line);
          } else {
            line.classList.add("active");
          }
          line.scrollIntoView({ block: "nearest", behavior: "smooth" });
        }

        const nextSeg = segments[i + 1];
        if (nextSeg && document.getElementById("useStudioNeural")?.checked && typeof window.ngFetchStudioTtsUrl === "function") {
          window.ngFetchStudioTtsUrl(nextSeg.spoken_text, { timeoutMs: 10000 });
        } else if (nextSeg && document.getElementById("useNeuralLive")?.checked) {
          this._prefetchKokoro(nextSeg.spoken_text);
        }
        if (i === 0 && this.slideIdx + 1 < this.lesson.slides.length && document.getElementById("useStudioNeural")?.checked && typeof window.ngFetchStudioTtsUrl === "function") {
          const nextSlideSegs = this._getSegmentsForSlide(this.slideIdx + 1);
          if (nextSlideSegs[0]) window.ngFetchStudioTtsUrl(nextSlideSegs[0].spoken_text, { timeoutMs: 10000 });
        } else if (i === 0 && this.slideIdx + 1 < this.lesson.slides.length && document.getElementById("useNeuralLive")?.checked) {
          const nextSlideSegs = this._getSegmentsForSlide(this.slideIdx + 1);
          if (nextSlideSegs[0]) this._prefetchKokoro(nextSlideSegs[0].spoken_text);
        }

        const cap = document.getElementById("ocCaption");
        if (cap) cap.textContent = seg.raw_text;

        const targetEl = window.PointerEngine ? window.PointerEngine.pointToSegment(seg) : null;
        this.applyAvatarPose(seg.pose || "speak", true, targetEl);

        await this._speakOneText(seg.spoken_text, seg.estimated_duration_ms || 2500, myToken);
        if (myToken !== this.playToken || this.state === "paused") return;

        await new Promise((r) => {
          this.advanceTimer = setTimeout(r, Math.min(550, seg.pause_ms || 200));
        });
      }

      if (myToken !== this.playToken) return;
      // Reveal takeaway & practical example gently at end of slide explanation
      const slNow = this.lesson.slides[this.slideIdx];
      if (slNow?.practical_example && document.getElementById("ocEnrichBox")) {
        document.getElementById("ocEnrichBox").style.display = "block";
      }
      if (slNow?.understanding_question && document.getElementById("ocTipBox")) {
        document.getElementById("ocTipBox").style.display = "block";
      }
      this.applyAvatarPose("appreciate", false, null);
      if (window.PointerEngine) window.PointerEngine.clearHighlight();
      this.segmentIdx = Math.max(0, segments.length - 1);
      this._persistCheckpoint("completed");

      const autoOn = document.getElementById("ocAutoPlay")?.checked;
      if (autoOn && this.slideIdx < this.lesson.slides.length - 1) {
        this._setState("transitioning");
        this.advanceTimer = setTimeout(() => {
          if (myToken === this.playToken && document.getElementById("ocAutoPlay")?.checked) {
            this.playFrom(this.slideIdx + 1, 0);
          }
        }, 650);
      } else {
        const cap = document.getElementById("ocCaption");
        const isLast = this.slideIdx >= this.lesson.slides.length - 1;
        if (window.OC) window.OC.paused = true;
        if (cap) cap.textContent = isLast ? "End of lecture reached." : "Slide finished — press Continue for next slide.";
        this._setState(isLast ? "completed" : "idle");
      }
    }

    pause() {
      if (this.state === "speaking" || this.state === "transitioning") {
        this.cancelAllAudio();
        if (window.OC) window.OC.paused = true;
        this._setState("paused");
        this.applyAvatarPose("listen", false, null);
        this._persistCheckpoint("paused");
      } else if (typeof window.toast === "function" && this.state === "idle") {
        window.toast("Press Explain or Continue ▶ to start teaching.");
      }
    }

    resume() {
      if (!this.hasActiveLesson()) return;
      if (window.OC) window.OC.paused = false;
      const cp = this.lastStopCheckpoint || { slideIdx: this.slideIdx, segmentIdx: this.segmentIdx };
      this.lastStopCheckpoint = null;
      this.playFrom(cp.slideIdx, cp.segmentIdx);
    }

    continueTeaching() {
      if (!this.hasActiveLesson()) return;
      const qaPanel = document.getElementById("ocQA");
      if ((qaPanel && qaPanel.classList.contains("on")) || this.state === "listening" || this.state === "answering") {
        this.resumeAfterQuestion();
        return;
      }
      if (this.state === "paused" || this.state === "stopped") {
        this.resume();
        return;
      }
      if (this.state === "transitioning") {
        this.nextSlide();
        return;
      }
      if (this.state === "ready") {
        this.playFrom(this.slideIdx, 0);
        return;
      }
      const segs = this._getSegmentsForSlide(this.slideIdx);
      if (this.state === "speaking") {
        if (this.segmentIdx + 1 < segs.length) {
          this.playFrom(this.slideIdx, this.segmentIdx + 1);
        } else if (this.slideIdx < this.lesson.slides.length - 1) {
          this.playFrom(this.slideIdx + 1, 0);
        } else {
          this.stop();
          this._setState("completed");
          this.applyAvatarPose("appreciate", false, null);
          if (typeof window.toast === "function") window.toast("Final slide reached. Press Repeat to replay this slide.");
        }
        return;
      }
      // idle / completed / error state
      if (this.slideIdx < this.lesson.slides.length - 1) {
        this.playFrom(this.slideIdx + 1, 0);
      } else {
        this.applyAvatarPose("appreciate", false, null);
        this._setState("completed");
        if (typeof window.toast === "function") window.toast("End of lecture reached. Press Repeat to replay this slide.");
      }
    }

    onAutoToggle(checked) {
      if (typeof window.ocSyncAutoUI === "function") window.ocSyncAutoUI();
      if (!this.hasActiveLesson()) return;
      if (!checked) {
        if (this.state === "transitioning") {
          clearTimeout(this.advanceTimer);
          this._setState("idle");
        } else if (this.state === "speaking") {
          this._setState("speaking");
        }
        return;
      }
      if (this.state === "paused") {
        this.resume();
      } else if (this.state === "ready") {
        this._setState("ready", "Auto-Advance ON — click ▶ Start Teaching");
      } else if (this.state === "idle") {
        const nextIdx = this.slideIdx < this.lesson.slides.length - 1 ? this.slideIdx + 1 : this.slideIdx;
        this.playFrom(nextIdx, 0);
      } else if (this.state === "speaking") {
        this._setState("speaking");
      }
    }

    stop() {
      this.lastStopCheckpoint = { slideIdx: this.slideIdx, segmentIdx: this.segmentIdx };
      this.cancelAllAudio();
      if (window.OC) window.OC.paused = true;
      if (window.PointerEngine) window.PointerEngine.clearHighlight();
      const cap = document.getElementById("ocCaption");
      if (cap) cap.textContent = "Stopped — press Continue or Start Teaching to resume from checkpoint.";
      this._setState("stopped");
      this._persistCheckpoint("paused");
    }

    repeatSlide() {
      if (!this.hasActiveLesson()) return;
      this.playFrom(this.slideIdx, 0);
    }

    async explainVariant(variant = "simpler") {
      if (!this.hasActiveLesson()) return false;
      this.interruptedAt = { slideIdx: this.slideIdx, segmentIdx: this.segmentIdx };
      this.cancelAllAudio();
      const myToken = ++this.playToken;

      const sl = this.lesson.slides[this.slideIdx];
      const qaPanel = document.getElementById("ocQA");
      const qaTitle = document.getElementById("ocQATitle");
      const qaBody = document.getElementById("ocQABody");
      if (qaPanel) qaPanel.classList.add("on");
      if (qaTitle) {
        qaTitle.textContent =
          variant === "simpler"
            ? `Simpler Explanation — ${sl?.title || "Current Slide"}`
            : `Detailed Explanation — ${sl?.title || "Current Slide"}`;
      }
      if (qaBody) qaBody.innerHTML = '<p style="color:var(--acc-hover)">Preparing tailored explanation…</p>';

      this._setState("answering");
      this.applyAvatarPose("think", false, null);

      const cfg = typeof window.AnnaNextGenBridge?.getConfig === "function" ? window.AnnaNextGenBridge.getConfig() : null;
      let text = "";
      let spoken = "";
      try {
        const res = await (window.ngApiFetch || fetch)("/api/lessons/explain-slide", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            session_id: this.sessionId,
            lesson_id: this.lesson.lesson_id,
            slide_id: sl.slide_id,
            variant,
            config: cfg,
            allow_deterministic_fallback: true,
          }),
        });
        if (res.ok) {
          const data = await res.json();
          text = data.explanation || "";
          spoken = data.spoken_text || text;
        }
      } catch {}

      if (!text) {
        text =
          variant === "simpler"
            ? `In simple terms: ${(sl?.visible_bullets || [sl?.title]).join("; ")}.`
            : `In detail: ${sl?.teacher_narration || (sl?.visible_bullets || []).join(" ")}`;
        spoken = text;
      }

      if (qaBody) qaBody.innerHTML = `<div style="white-space:pre-wrap">${escHtml(text)}</div>`;
      if (typeof window.renderMathIn === "function" && qaBody) window.renderMathIn(qaBody);
      this.applyAvatarPose("explain", true, null);
      await this._speakOneText(spoken, Math.min(9000, spoken.length * 55), myToken);
      if (myToken === this.playToken) {
        this.applyAvatarPose("wait", false, null);
      }
      return true;
    }

    async goToSlide(targetIdx, opts = {}) {
      if (!this.hasActiveLesson()) return;
      const idx = Math.max(0, Math.min(this.lesson.slides.length - 1, Number(targetIdx) || 0));
      const wasActive = ["speaking", "transitioning", "answering"].includes(this.state);
      const shouldPlay = Boolean(opts.forcePlay) || wasActive;
      this.cancelAllAudio();
      if (window.PointerEngine) window.PointerEngine.clearHighlight();
      this.slideIdx = idx;
      this.segmentIdx = 0;
      this.lastStopCheckpoint = this.state === "paused" || this.state === "stopped" ? { slideIdx: idx, segmentIdx: 0 } : null;
      if (shouldPlay) {
        if (typeof window.ngArmSpeech === "function") window.ngArmSpeech();
        await this.playFrom(idx, 0);
      } else {
        await this.renderCurrentSlide();
        if (this.state === "completed") this._setState("ready");
      }
    }

    nextSlide() {
      if (!this.hasActiveLesson()) return;
      if (this.slideIdx < this.lesson.slides.length - 1) {
        this.goToSlide(this.slideIdx + 1);
      } else if (typeof window.toast === "function") {
        window.toast("Already on the last slide.");
      }
    }

    prevSlide() {
      if (!this.hasActiveLesson()) return;
      if (this.slideIdx > 0) {
        this.goToSlide(this.slideIdx - 1);
      } else if (typeof window.toast === "function") {
        window.toast("Already on the first slide.");
      }
    }

    async interruptForQuestion(question) {
      if (!this.hasActiveLesson()) return false;
      this.interruptedAt = { slideIdx: this.slideIdx, segmentIdx: this.segmentIdx };
      this.cancelAllAudio();
      const myToken = ++this.playToken;

      this._setState("listening");
      this.applyAvatarPose("listen", false, null);

      try {
        await (window.ngApiFetch || fetch)(`/api/sessions/${encodeURIComponent(this.sessionId)}/playback/interrupt`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            lesson_id: this.lesson.lesson_id,
            slide_index: this.interruptedAt.slideIdx,
            segment_index: this.interruptedAt.segmentIdx,
            question,
          }),
        });
      } catch {}

      const qaPanel = document.getElementById("ocQA");
      const qaTitle = document.getElementById("ocQATitle");
      const qaBody = document.getElementById("ocQABody");
      if (qaPanel) qaPanel.classList.add("on");
      if (qaTitle) qaTitle.textContent = "Student Question — " + question.slice(0, 64);
      if (qaBody) qaBody.innerHTML = '<p style="color:#fbbf24">Prof. Anna is consulting your uploaded course material…</p>';

      this.applyAvatarPose("think", false, null);
      const sl = this.lesson.slides[this.slideIdx];
      let answerText = "";
      if (typeof window.callBestAI === "function") {
        const res = await window.callBestAI({
          mode: "qa",
          question,
          slideTitle: sl?.title,
          indianStyle: this.lesson.teaching_style !== "international",
          level: this.lesson.audience_level,
          context: (sl?.visible_bullets || []).join(" ") + " " + (sl?.teacher_narration || ""),
        });
        if (res && res.text) answerText = res.text;
      }

      if (!answerText) {
        try {
          const qaRes = await (window.ngApiFetch || fetch)("/api/qa/ask", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              session_id: this.sessionId,
              question,
              active_doc_id: this.lesson.source_doc_id,
              current_page_or_slide: (sl?.source_refs && sl.source_refs[0]) || this.slideIdx + 1,
              current_slide_title: sl?.title || null,
              level: this.lesson.audience_level,
              teaching_style: this.lesson.teaching_style,
              top_k: 6,
              allow_extractive_fallback: true,
            }),
          });
          if (qaRes.ok) {
            const qd = await qaRes.json();
            answerText = qd.answer || "";
            if (qd.citations && qd.citations.length) {
              answerText +=
                "\n\nSources: " +
                qd.citations.slice(0, 3).map((c) => `[${c.doc_title} • p./Slide ${c.page_or_slide}]`).join("  ");
            }
          }
        } catch {}
      }

      if (!answerText) {
        answerText = `Based on "${sl?.title || "this slide"}": ${(sl?.visible_bullets || []).join("; ")}.`;
      }

      if (qaBody) {
        let imgExtra = "";
        const imgVe = (sl?.visual_elements || []).find((v) => v.kind === "image" && (v.data_url || v.asset_url));
        if (imgVe && /\b(fig|figure|diagram|chart|graph|image|picture|show)\b/i.test(question)) {
          const src = imgVe.data_url || imgVe.asset_url;
          imgExtra = `<div style="margin-top:8px"><img src="${escHtml(src)}" alt="${escHtml(imgVe.caption || imgVe.title)}" style="max-width:100%;max-height:220px;object-fit:contain;background:#fff;border-radius:6px;border:1px solid var(--acc);padding:3px"></div>`;
        }
        qaBody.innerHTML = `<div style="white-space:pre-wrap">${escHtml(answerText)}</div>${imgExtra}`;
      }
      if (typeof window.renderMathIn === "function" && qaBody) window.renderMathIn(qaBody);

      this._setState("answering");
      this.applyAvatarPose("explain", true, null);
      await this._speakOneText(answerText, Math.min(8000, answerText.length * 55), myToken);
      if (myToken === this.playToken) {
        this.applyAvatarPose("wait", false, null);
      }
      return true;
    }

    async resumeAfterQuestion() {
      const qaPanel = document.getElementById("ocQA");
      if (qaPanel) qaPanel.classList.remove("on");
      let sIdx = this.interruptedAt ? this.interruptedAt.slideIdx : this.slideIdx;
      let segIdx = this.interruptedAt ? this.interruptedAt.segmentIdx : this.segmentIdx;

      if (this.lesson && this.sessionId) {
        try {
          const r = await (window.ngApiFetch || fetch)(`/api/sessions/${encodeURIComponent(this.sessionId)}/playback/resume`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ lesson_id: this.lesson.lesson_id }),
          });
          if (r.ok) {
            const rd = await r.json();
            sIdx = rd.slide_index;
            segIdx = rd.segment_index;
          }
        } catch {}
      }
      this.interruptedAt = null;
      this.playFrom(sIdx, segIdx);
    }
  }

  window.AnnaTeachingController = new AnnaTeachingController();
})();
