/* Anna GARRF AI — Continuous Teaching, Progressive Blackboard, Pause-Aware Timer & Slide Navigation Controller */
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

  function formatMMSS(ms) {
    const totalSec = Math.max(0, Math.floor((ms || 0) / 1000));
    const m = Math.floor(totalSec / 60);
    const s = totalSec % 60;
    return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  }

  function renderChartSvg(chart) {
    if (!chart || !Array.isArray(chart.categories) || !chart.categories.length) return "";
    const vals = (chart.values || []).map((v) => Number(v) || 0);
    const maxV = Math.max(1, ...vals.map((v) => Math.abs(v)));
    const w = 360;
    const h = 165;
    const padL = 34;
    const padB = 34;
    const innerW = w - padL - 12;
    const innerH = h - padB - 20;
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
      shapes += `<polyline fill="none" stroke="#6ee7b7" stroke-width="3" points="${pts}"/>`;
      vals.forEach((v, i) => {
        const x = padL + step * i + step / 2;
        const y = 16 + innerH - (Math.max(0, v) / maxV) * innerH;
        shapes += `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="4.5" fill="#e0be6f"/>`;
      });
    } else {
      const bw = Math.max(14, Math.min(44, step * 0.62));
      vals.forEach((v, i) => {
        const bh = (Math.max(0, v) / maxV) * innerH;
        const x = padL + step * i + (step - bw) / 2;
        const y = 16 + innerH - bh;
        shapes += `<rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${bw.toFixed(1)}" height="${bh.toFixed(1)}" rx="3" fill="${i % 2 === 0 ? "#2f9e6f" : "#c49a45"}"/>`;
        shapes += `<text x="${(x + bw / 2).toFixed(1)}" y="${Math.max(12, y - 4).toFixed(1)}" fill="#f4efe4" font-size="10" text-anchor="middle">${escHtml(v)}</text>`;
      });
    }

    const labels = chart.categories
      .map((c, i) => {
        const x = padL + step * i + step / 2;
        return `<text x="${x.toFixed(1)}" y="${h - 8}" fill="#d6cfc0" font-size="10" text-anchor="middle">${escHtml(String(c).slice(0, 10))}</text>`;
      })
      .join("");

    return `
      <div class="ng-visual-card" data-el-id="chart-0">
        <div class="ng-visual-title">📊 ${escHtml(chart.title || chart.series_name || "Data Chart")}</div>
        <svg viewBox="0 0 ${w} ${h}" style="width:100%;max-height:195px;display:block">
          <line x1="${padL}" y1="16" x2="${padL}" y2="${16 + innerH}" stroke="#9c9689" stroke-width="1"/>
          <line x1="${padL}" y1="${16 + innerH}" x2="${w - 8}" y2="${16 + innerH}" stroke="#9c9689" stroke-width="1"/>
          ${shapes}
          ${labels}
        </svg>
      </div>`;
  }

  class AnnaTeachingController {
    constructor() {
      // idle | preparing | ready | speaking | paused | stopped | seeking | answering | completed | error
      this.state = "idle";
      this.lesson = null;
      this.sessionId = null;
      this.preparedSlides = [];
      this.slideIdx = 0;
      this.segmentIdx = 0;
      this.playToken = 0;
      this.activeAudio = null;
      this.advanceTimer = null;
      this.silentTimer = null;
      this.clockTimer = null;
      this.lastClockTs = 0;
      this.elapsedMs = 0;
      this.isMeasuredDuration = false;
      this.revealAll = false;
      this.leftViewMode = "generated"; // "generated" | "original"
      this.prefetchCache = new Map();
      this.interruptedAt = null;
      this._boundRateSync = null;
    }

    _currentSpeed() {
      const ocRate = document.getElementById("ocRate");
      const mainRate = document.getElementById("rate");
      const val = Number((ocRate && ocRate.value) || (mainRate && mainRate.value) || 1.0);
      return Math.max(0.5, Math.min(2.0, val || 1.0));
    }

    _setState(next) {
      this.state = next;
      const badge = document.getElementById("ocStatus");
      if (badge) {
        const labels = {
          idle: "Ready",
          preparing: "Preparing narration…",
          ready: "Lecture ready",
          speaking: "Prof. Anna Teaching…",
          paused: "Paused",
          stopped: "Stopped",
          seeking: "Jumping to slide…",
          answering: "Answering question…",
          completed: "✔ Lecture completed",
          error: "Playback notice",
        };
        badge.textContent = labels[next] || next;
      }
      const pauseBtn = document.getElementById("ocPause");
      if (pauseBtn) {
        pauseBtn.textContent = next === "paused" ? "▶ Resume" : "⏸ Pause";
      }
      document.body.dataset.ngPlaybackState = next;
      this._syncClockTicking();
      this._updateTimelineUI();
    }

    _computeTotalEstimatedMs() {
      if (!this.hasActiveLesson()) return 0;
      const speed = this._currentSpeed();
      let total = 0;
      for (let i = 0; i < this.lesson.slides.length; i++) {
        const segs = this._getSegmentsForSlide(i);
        for (const seg of segs) {
          const baseMs = seg._baseMs || Math.max(1400, (seg.spoken_text.split(/\s+/).length / 2.45) * 1000);
          total += baseMs / speed + (seg.pause_ms || 250);
        }
        total += 600;
      }
      return Math.round(total);
    }

    _computeElapsedBefore(slideIndex, segmentIndex) {
      if (!this.hasActiveLesson()) return 0;
      const speed = this._currentSpeed();
      let acc = 0;
      for (let i = 0; i < slideIndex && i < this.lesson.slides.length; i++) {
        for (const seg of this._getSegmentsForSlide(i)) {
          const baseMs = seg._baseMs || Math.max(1400, (seg.spoken_text.split(/\s+/).length / 2.45) * 1000);
          acc += baseMs / speed + (seg.pause_ms || 250);
        }
        acc += 600;
      }
      if (slideIndex < this.lesson.slides.length) {
        const curSegs = this._getSegmentsForSlide(slideIndex);
        for (let j = 0; j < segmentIndex && j < curSegs.length; j++) {
          const seg = curSegs[j];
          const baseMs = seg._baseMs || Math.max(1400, (seg.spoken_text.split(/\s+/).length / 2.45) * 1000);
          acc += baseMs / speed + (seg.pause_ms || 250);
        }
      }
      return Math.round(acc);
    }

    _syncClockTicking() {
      if (this.state === "speaking") {
        if (!this.clockTimer) {
          this.lastClockTs = performance.now();
          this.clockTimer = setInterval(() => {
            if (this.state !== "speaking") return;
            const now = performance.now();
            const dt = Math.min(1000, Math.max(0, now - this.lastClockTs));
            this.lastClockTs = now;
            this.elapsedMs += dt;
            this._updateTimelineUI();
          }, 250);
        }
      } else {
        if (this.clockTimer) {
          clearInterval(this.clockTimer);
          this.clockTimer = null;
        }
      }
    }

    _updateTimelineUI() {
      if (!this.hasActiveLesson()) return;
      const totalSlides = this.lesson.slides.length;
      const totalMs = Math.max(1000, this._computeTotalEstimatedMs());
      const shownElapsed = Math.min(totalMs, Math.max(0, this.elapsedMs));
      const suffix = this.isMeasuredDuration ? "" : " est.";

      const timerLbl = document.getElementById("ocTimerLbl");
      if (timerLbl) {
        timerLbl.textContent = `⏱ ${formatMMSS(shownElapsed)} / ${this.isMeasuredDuration ? "" : "~"}${formatMMSS(totalMs)}${suffix}`;
      }
      const idxEl = document.getElementById("ocIdx");
      if (idxEl) {
        idxEl.textContent = `Slide ${this.slideIdx + 1}/${totalSlides}`;
      }
      const bar = document.getElementById("ocBarFill");
      if (bar) {
        const pct = Math.min(100, Math.max(((this.slideIdx + 1) / Math.max(1, totalSlides)) * 100 * 0.25, (shownElapsed / totalMs) * 100));
        bar.style.width = `${pct.toFixed(1)}%`;
      }
      const sel = document.getElementById("ocSlideSel");
      if (sel && sel.value !== String(this.slideIdx)) {
        sel.value = String(this.slideIdx);
      }
    }

    _syncRateInputs() {
      if (this._boundRateSync) return;
      const mainRate = document.getElementById("rate");
      const ocRate = document.getElementById("ocRate");
      const mainVal = document.getElementById("rateVal");
      const ocVal = document.getElementById("ocRateVal");
      const apply = (val) => {
        const num = Math.max(0.7, Math.min(1.5, Number(val) || 1.0));
        if (mainRate) mainRate.value = String(num);
        if (ocRate) ocRate.value = String(num);
        if (mainVal) mainVal.textContent = `${num.toFixed(2).replace(/\.?0+$/, "")}×`;
        if (ocVal) ocVal.textContent = `${num.toFixed(2).replace(/\.?0+$/, "")}×`;
        if (this.activeAudio) this.activeAudio.playbackRate = num;
        this._updateTimelineUI();
      };
      this._boundRateSync = apply;
      if (mainRate) mainRate.addEventListener("input", (e) => apply(e.target.value));
      if (ocRate) ocRate.addEventListener("input", (e) => apply(e.target.value));
      apply((mainRate && mainRate.value) || 1.0);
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
      if (targetEl && typeof window.moveTeacherToElement === "function" && targetEl.closest("#ocBoard")) {
        window.moveTeacherToElement(targetEl, true);
      }
    }

    cancelAllAudio() {
      this.playToken++;
      clearTimeout(this.advanceTimer);
      clearTimeout(this.silentTimer);
      if (this.clockTimer) {
        clearInterval(this.clockTimer);
        this.clockTimer = null;
      }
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

    async loadLesson(lesson, sessionId, options = {}) {
      this.cancelAllAudio();
      this._syncRateInputs();
      this.lesson = lesson;
      this.sessionId = sessionId;
      this.slideIdx = options.startSlideIdx ? Math.max(0, Math.min(lesson.slides.length - 1, options.startSlideIdx)) : 0;
      this.segmentIdx = options.startSegmentIdx || 0;
      this.prefetchCache.clear();
      this.isMeasuredDuration = false;
      this.revealAll = false;
      this._setState("preparing");

      if (Array.isArray(options.preparedSlides) && options.preparedSlides.length) {
        this.preparedSlides = options.preparedSlides;
      } else {
        try {
          const res = await (window.ngApiFetch || fetch)("/api/teaching/prepare-narration", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              session_id: sessionId,
              lesson_id: lesson.lesson_id,
              speed: 1.0,
            }),
          });
          if (res.ok) {
            const data = await res.json();
            this.preparedSlides = (data.slides || []).map((sl) => ({
              ...sl,
              segments: (sl.segments || []).map((seg) => ({
                ...seg,
                _baseMs: seg.estimated_duration_ms || 2500,
              })),
            }));
          } else {
            this.preparedSlides = [];
          }
        } catch {
          this.preparedSlides = [];
        }
      }

      this.elapsedMs = this._computeElapsedBefore(this.slideIdx, this.segmentIdx);
      this._syncLegacyOCSlides();
      this._populateSlideSelector();
      this._setState("ready");

      // Persist prepared lesson into browser Lecture Library automatically
      if (window.LectureLibrary && !options.skipLibrarySave) {
        window.LectureLibrary.saveFromLesson(lesson, this.preparedSlides).catch(() => {});
      }
    }

    _populateSlideSelector() {
      const sel = document.getElementById("ocSlideSel");
      if (!sel || !this.hasActiveLesson()) return;
      sel.innerHTML = this.lesson.slides
        .map((sl, i) => `<option value="${i}">${i + 1}. ${escHtml(String(sl.title || "Slide").slice(0, 26))}</option>`)
        .join("");
      sel.value = String(this.slideIdx);
    }

    _syncLegacyOCSlides() {
      if (!window.OC || !this.lesson) return;
      window.OC.slides = this.lesson.slides.map((sl) => ({
        title: sl.title,
        meta: `${sl.layout_type.replace(/_/g, " ")} · Source p.${(sl.source_refs || [1]).join(", ")}`,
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
    }

    _renderLeftSurface() {
      if (!this.hasActiveLesson()) return;
      const sl = this.lesson.slides[this.slideIdx];
      if (!sl) return;
      const hdr = document.getElementById("ocSourceHeader");
      const previewEl = document.getElementById("ocGeneratedPreview");
      const cvWrap = document.getElementById("ocCanvasWrap");
      const docView = document.getElementById("ocDocView");
      const viewSlideBtn = document.getElementById("ocViewSlideBtn");
      const viewOrigBtn = document.getElementById("ocViewOrigBtn");
      const activeDocState = typeof S !== "undefined" ? S : window.S;
      const hasSourceDoc = Boolean(activeDocState && activeDocState.doc);

      const isPptxPreserved = this.lesson.workflow === "pptx_teaching";
      if (viewSlideBtn) viewSlideBtn.style.display = "inline-flex";
      if (viewOrigBtn) viewOrigBtn.style.display = hasSourceDoc ? "inline-flex" : "none";

      if (this.leftViewMode === "original" && hasSourceDoc) {
        if (previewEl) previewEl.style.display = "none";
        if (hdr) hdr.textContent = isPptxPreserved ? "Original PPTX" : `Original Source · p.${(sl.source_refs || [1])[0]}`;
        const srcPage = (sl.source_refs && sl.source_refs[0]) || 1;
        if (typeof OC !== "undefined") OC.page = srcPage;
        else if (window.OC) window.OC.page = srcPage;
        if (typeof ocRenderPage === "function") ocRenderPage(srcPage);
        else if (typeof window.ocRenderPage === "function") window.ocRenderPage(srcPage);
        return;
      }

      // Show clean Left-Side Presentation Slide Preview
      if (cvWrap) cvWrap.style.display = "none";
      if (docView) docView.style.display = "none";
      if (previewEl) {
        previewEl.style.display = "block";
        const badgeLabel = isPptxPreserved
          ? `Original PPTX · Slide ${this.slideIdx + 1}/${this.lesson.slides.length}`
          : this.lesson.generation_mode === "ai_generated"
            ? `Generated Slide ${this.slideIdx + 1}/${this.lesson.slides.length}`
            : `Structured Draft Slide ${this.slideIdx + 1}/${this.lesson.slides.length}`;
        if (hdr) hdr.textContent = badgeLabel;
        const bullets = (sl.visible_bullets || [])
          .map((b, i) => `<li data-el-id="${escHtml(sl.slide_id)}_b${i + 1}">${escHtml(b)}</li>`)
          .join("");
        const eqs = (sl.equations || [])
          .map((eq, i) => `<div data-el-id="${escHtml(sl.slide_id)}_eq${i + 1}" style="background:#ece8dc;border-left:3px solid #1e4d3b;padding:6px 10px;margin:6px 0;font-family:Cambria Math,serif;font-weight:700">${escHtml(eq)}</div>`)
          .join("");
        const srcTag = (sl.source_refs || []).length
          ? `<div style="margin-top:10px;font-size:11px;color:#57534e;border-top:1px solid #d6d0c4;padding-top:6px">Source reference: ${isPptxPreserved ? "Slide" : "Page(s)"} ${escHtml(sl.source_refs.join(", "))} · Layout: ${escHtml(sl.layout_type.replace(/_/g, " "))}</div>`
          : "";
        previewEl.innerHTML =
          `<div class="ng-slide-source-preview">` +
          `<div style="font-size:11px;font-weight:700;color:#8c6821;text-transform:uppercase;letter-spacing:.04em;margin-bottom:4px">${escHtml(badgeLabel)}</div>` +
          `<h3 data-el-id="${escHtml(sl.slide_id)}_heading">${escHtml(sl.title)}</h3>` +
          (bullets ? `<ul>${bullets}</ul>` : "") +
          eqs +
          srcTag +
          `</div>`;
        if (typeof window.renderMathIn === "function") window.renderMathIn(previewEl);
      }
    }

    openClassroomAndStart(startTeaching = true) {
      if (!this.hasActiveLesson()) return;
      const ov = document.getElementById("ocOverlay");
      if (!ov) return;
      this._syncLegacyOCSlides();
      this._populateSlideSelector();
      const auto = document.getElementById("ocAutoPlay");
      if (auto) auto.checked = true;
      if (typeof window.ocSyncAutoUI === "function") window.ocSyncAutoUI();

      // Open in split-screen classroom view by default so left slide + right blackboard are both visible
      const mainGrid = document.getElementById("ocMain");
      if (mainGrid) mainGrid.classList.remove("no-src");
      if (window.OC) window.OC.showSrc = true;
      const srcBtn = document.getElementById("ocSourceBtn");
      if (srcBtn) srcBtn.textContent = "📄 Hide Source";

      const isPptx = this.lesson.workflow === "pptx_teaching";
      const modeTag = isPptx
        ? "Original PPTX"
        : this.lesson.generation_mode === "ai_generated"
          ? "AI Presentation"
          : "Structured Draft";
      document.getElementById("ocPaperTitle").textContent = this.lesson.lesson_title || "Anna GARRF AI Classroom";
      document.getElementById("ocPaperMeta").textContent =
        `${this.lesson.slides.length} Slides · ${modeTag} · ${this.lesson.audience_level.toUpperCase()}`;

      const sb = document.getElementById("ocStyleBadge");
      if (sb) {
        const isIndian = this.lesson.teaching_style !== "international";
        sb.className = isIndian ? "indian" : "foreign";
        sb.textContent = isIndian ? "🇮🇳 Indian Classroom" : "🌍 International Style";
      }
      const mb = document.getElementById("ocModelUsedBadge");
      if (mb) {
        mb.textContent = this.lesson.generation_mode === "ai_generated"
          ? (typeof window.activeAiLabel === "function" ? window.activeAiLabel() : this.lesson.provider_used)
          : (isPptx ? "📊 Preserved PPTX" : "📝 Structured Draft (No AI)");
      }

      // Wire left-surface view switcher once
      const vSlide = document.getElementById("ocViewSlideBtn");
      const vOrig = document.getElementById("ocViewOrigBtn");
      if (vSlide && !vSlide.dataset.ngBound) {
        vSlide.dataset.ngBound = "1";
        vSlide.addEventListener("click", () => {
          this.leftViewMode = "generated";
          this._renderLeftSurface();
        });
      }
      if (vOrig && !vOrig.dataset.ngBound) {
        vOrig.dataset.ngBound = "1";
        vOrig.addEventListener("click", () => {
          this.leftViewMode = "original";
          this._renderLeftSurface();
        });
      }

      ov.classList.add("on");
      if (typeof window.triggerTeacherEntrance === "function") {
        window.triggerTeacherEntrance();
      }
      const activeDocState = typeof S !== "undefined" ? S : window.S;
      this.leftViewMode = isPptx && activeDocState && activeDocState.doc ? "original" : "generated";
      this.renderCurrentSlide();
      this._updateTimelineUI();

      if (startTeaching) {
        const myStartToken = this.playToken;
        setTimeout(() => {
          if (myStartToken === this.playToken && ov.classList.contains("on") && this.state !== "paused" && this.state !== "stopped") {
            this.playFrom(this.slideIdx, this.segmentIdx);
          }
        }, 650);
      }
    }

    renderCurrentSlide(revealedCount = null) {
      if (!this.hasActiveLesson()) return;
      const sl = this.lesson.slides[this.slideIdx];
      if (!sl) return;
      if (window.OC) window.OC.idx = this.slideIdx;
      if (window.PointerEngine) window.PointerEngine.clearHighlight();

      const total = this.lesson.slides.length;
      const titleEl = document.getElementById("ocSlideTitle");
      if (titleEl) {
        titleEl.textContent = sl.title;
        titleEl.setAttribute("data-el-id", `${sl.slide_id}_heading`);
      }
      const metaEl = document.getElementById("ocSlideMeta");
      if (metaEl) {
        const refKind = this.lesson.workflow === "pptx_teaching" ? "Slide" : "p.";
        metaEl.textContent = `Prof. Anna Blackboard Notes · Ref ${refKind}${(sl.source_refs || [1]).join(", ")} · Slide ${this.slideIdx + 1}/${total}`;
      }

      const wrap = document.getElementById("ocBoardWrap");
      if (wrap && this.lesson.theme === "dark_classroom") {
        wrap.className = "theme-dark";
      } else if (wrap && this.lesson.theme === "minimal_professional") {
        wrap.className = "theme-light";
      } else if (wrap) {
        wrap.className = "";
      }

      const bodyEl = document.getElementById("ocSlideBody");
      if (bodyEl) {
        const bullets = sl.visible_bullets || [];
        const segments = this._getSegmentsForSlide(this.slideIdx);
        const showAll = this.revealAll || revealedCount === null;
        const bulletLimit = showAll ? bullets.length : Math.min(bullets.length, Math.max(1, revealedCount));

        const bulletsHtml = bullets
          .map((b, i) => {
            const hidden = !showAll && i >= bulletLimit;
            const cls = hidden ? "ng-chalk-hidden" : "ng-chalk-reveal";
            return `<li data-b="${i}" data-el-id="${escHtml(sl.slide_id)}_b${i + 1}" class="${cls}">${escHtml(b)}</li>`;
          })
          .join("");

        // Render ONLY genuine non-text visual cards (NO duplicate heading/bullet cards!)
        let visualsHtml = "";
        (sl.visual_elements || []).forEach((ve, i) => {
          if (ve.kind === "heading" || ve.kind === "bullet" || ve.kind === "callout") return;
          const id = ve.element_id || `ve-${i}`;
          if (ve.kind === "equation") {
            visualsHtml += `<div class="ng-visual-card ng-eq-card ng-chalk-reveal" data-el-id="${escHtml(id)}"><div class="ng-visual-title">∑ ${escHtml(ve.title || "Equation")}</div><div class="ng-eq-math">${escHtml(ve.content)}</div></div>`;
          } else if (ve.kind === "table" && ve.rows && ve.rows.length) {
            const rowsHtml = ve.rows
              .map((r, rIdx) => `<tr>${r.map((c) => (rIdx === 0 ? `<th>${escHtml(c)}</th>` : `<td>${escHtml(c)}</td>`)).join("")}</tr>`)
              .join("");
            visualsHtml += `<div class="ng-visual-card ng-chalk-reveal" data-el-id="${escHtml(id)}"><div class="ng-visual-title">📋 ${escHtml(ve.title || "Table")}</div><div style="overflow-x:auto"><table class="ng-table">${rowsHtml}</table></div></div>`;
          } else if (ve.kind === "image") {
            visualsHtml += `<div class="ng-visual-card ng-chalk-reveal" data-el-id="${escHtml(id)}"><div class="ng-visual-title">🖼 ${escHtml(ve.title || "Source Visual")}</div><div style="font-size:12px;color:#e7dfc8">${escHtml(ve.content || "Inspect this visual in the Original Source pane on the left.")}</div></div>`;
          } else if (ve.kind === "diagram" && !(sl.diagram_nodes && sl.diagram_nodes.length)) {
            visualsHtml += `<div class="ng-visual-card ng-chalk-reveal" data-el-id="${escHtml(id)}"><div class="ng-visual-title">🔀 ${escHtml(ve.title || "Concept Flow")}</div><div style="font-size:12.5px">${escHtml(ve.content)}</div></div>`;
          }
        });

        if (sl.diagram_nodes && sl.diagram_nodes.length) {
          const nodes = sl.diagram_nodes
            .map((n, i) => `<span class="ng-flow-node" data-el-id="node-${i}">${escHtml(n)}</span>${i < sl.diagram_nodes.length - 1 ? '<span class="ng-flow-arrow">→</span>' : ""}`)
            .join("");
          visualsHtml += `<div class="ng-visual-card ng-chalk-reveal" data-el-id="${escHtml(sl.slide_id)}_diag1"><div class="ng-visual-title">🔀 Concept Flow</div><div class="ng-flow-row">${nodes}</div></div>`;
        }

        if (sl.chart_spec) {
          visualsHtml += renderChartSvg(sl.chart_spec);
        }

        if (!visualsHtml && sl.equations && sl.equations.length) {
          visualsHtml += sl.equations
            .map((eq, i) => `<div class="ng-visual-card ng-eq-card ng-chalk-reveal" data-el-id="${escHtml(sl.slide_id)}_eq${i + 1}"><div class="ng-visual-title">∑ Equation ${i + 1}</div><div class="ng-eq-math">${escHtml(eq)}</div></div>`)
            .join("");
        }

        // Progressive blackboard chalk notes strip
        const chalkNotes = segments
          .map((seg, si) => ({ note: (seg.blackboard_note || "").trim(), si }))
          .filter((x) => x.note);
        const notesHtml = chalkNotes.length
          ? `<div class="ng-board-notes" id="ngBoardNotes"><div class="ng-board-notes-title">🖍 Progressive Board Notes</div>${chalkNotes
              .map(({ note, si }) => `<div class="ng-board-note-item${!showAll && si > 0 ? " ng-chalk-hidden" : " ng-chalk-reveal"}" data-note-seg="${si}">${escHtml(note)}</div>`)
              .join("")}</div>`
          : "";

        bodyEl.innerHTML =
          `<div class="slide-grid${visualsHtml ? " has-img" : ""}">` +
          `<div><ul>${bulletsHtml}</ul>${notesHtml}</div>` +
          (visualsHtml ? `<div class="ng-visual-col">${visualsHtml}</div>` : "") +
          `</div>`;

        if (typeof window.renderMathIn === "function") {
          window.renderMathIn(bodyEl);
        }
      }

      const enrichEl = document.getElementById("ocEnrichBox");
      if (enrichEl) {
        if (sl.practical_example) {
          enrichEl.style.display = "block";
          enrichEl.setAttribute("data-el-id", `${sl.slide_id}_ex1`);
          enrichEl.innerHTML = `<b>Practical Example:</b> ${escHtml(sl.practical_example)}`;
          enrichEl.classList.toggle("ng-chalk-hidden", !this.revealAll && revealedCount === 0);
        } else {
          enrichEl.style.display = "none";
        }
      }

      const tipEl = document.getElementById("ocTipBox");
      if (tipEl) {
        if (sl.understanding_question) {
          tipEl.style.display = "block";
          tipEl.setAttribute("data-el-id", "quiz-box");
          tipEl.innerHTML = `<b>Check Your Understanding:</b> ${escHtml(sl.understanding_question)}`;
          tipEl.classList.toggle("ng-chalk-hidden", !this.revealAll && revealedCount !== null);
        } else {
          tipEl.style.display = "none";
        }
      }

      this._renderLeftSurface();
      this._updateTimelineUI();
    }

    _revealUpToSegment(segIndex) {
      if (this.revealAll) return;
      const segs = this._getSegmentsForSlide(this.slideIdx);
      const sl = this.lesson.slides[this.slideIdx];
      if (!sl) return;

      // Reveal bullets referenced by segments 0..segIndex
      for (let i = 0; i <= segIndex && i < segs.length; i++) {
        const s = segs[i];
        if (s.target_element_id) {
          const el = document.querySelector(`#ocBoard [data-el-id="${CSS.escape ? CSS.escape(s.target_element_id) : s.target_element_id}"]`);
          if (el && el.classList.contains("ng-chalk-hidden")) {
            el.classList.remove("ng-chalk-hidden");
            el.classList.add("ng-chalk-reveal");
          }
        }
        const noteEl = document.querySelector(`.ng-board-note-item[data-note-seg="${i}"]`);
        if (noteEl && noteEl.classList.contains("ng-chalk-hidden")) {
          noteEl.classList.remove("ng-chalk-hidden");
          noteEl.classList.add("ng-chalk-reveal");
        }
      }
      // On final segment of slide, reveal any remaining bullets + example + check question
      if (segIndex >= segs.length - 1) {
        document.querySelectorAll("#ocBoard .ng-chalk-hidden").forEach((node) => {
          node.classList.remove("ng-chalk-hidden");
          node.classList.add("ng-chalk-reveal");
        });
      }
      if (segIndex >= Math.max(0, segs.length - 2)) {
        const ex = document.getElementById("ocEnrichBox");
        if (ex) ex.classList.remove("ng-chalk-hidden");
      }
    }

    toggleRevealAll() {
      this.revealAll = !this.revealAll;
      const btn = document.getElementById("ocRevealAllBtn");
      if (btn) btn.textContent = this.revealAll ? "🖍 Progressive Board Mode" : "👁 Show All Board Notes";
      if (this.revealAll) {
        document.querySelectorAll("#ocBoard .ng-chalk-hidden").forEach((node) => {
          node.classList.remove("ng-chalk-hidden");
          node.classList.add("ng-chalk-reveal");
        });
      }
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
          estimated_duration_ms: Math.max(2000, Math.round((fallbackText.split(/\s+/).length / 2.45) * 1000)),
          _baseMs: Math.max(2000, Math.round((fallbackText.split(/\s+/).length / 2.45) * 1000)),
          pause_ms: 250,
          target_element_id: `${sl.slide_id}_heading`,
          surface: "board",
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

    async _speakOneText(spokenText, baseMs, myToken) {
      const rate = this._currentSpeed();
      const estMs = Math.max(1100, Math.round((baseMs || 2500) / rate));
      const useNeural = document.getElementById("useNeuralLive")?.checked;

      if (useNeural && typeof window.getKokoro === "function") {
        const blobUrl = await this._prefetchKokoro(spokenText);
        if (myToken !== this.playToken) return;
        if (blobUrl) {
          this.isMeasuredDuration = true;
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
              resolve();
            };
            const u = new SpeechSynthesisUtterance(spokenText);
            u.rate = rate;
            const voiceIdx = Number(document.getElementById("voice")?.value ?? -1);
            if (Array.isArray(window.voices) && window.voices[voiceIdx]) {
              u.voice = window.voices[voiceIdx];
              u.lang = u.voice.lang;
            }
            const safety = setTimeout(finish, Math.max(3000, Math.min(26000, estMs + 2800)));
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

      // Deterministic pacing fallback (muted/headless environments)
      await new Promise((resolve) => {
        this.silentTimer = setTimeout(resolve, Math.min(1800, Math.max(600, Math.round(estMs * 0.45))));
      });
    }

    async _persistCheckpoint(status) {
      if (!this.lesson || !this.sessionId) return;
      if (window.LectureLibrary) {
        window.LectureLibrary.updateCheckpoint(this.lesson.lesson_id, {
          slide_index: this.slideIdx,
          segment_index: this.segmentIdx,
          elapsed_ms: Math.round(this.elapsedMs),
          status,
        }).catch(() => {});
      }
      const validStatusMap = {
        idle: "idle",
        preparing: "preparing",
        ready: "idle",
        speaking: "speaking",
        paused: "paused",
        stopped: "idle",
        seeking: "transitioning",
        answering: "answering",
        completed: "completed",
        error: "error",
      };
      const apiStatus = validStatusMap[status] || "idle";
      try {
        await (window.ngApiFetch || fetch)(`/api/sessions/${encodeURIComponent(this.sessionId)}/playback`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            session_id: this.sessionId,
            lesson_id: this.lesson.lesson_id,
            status: apiStatus,
            slide_index: this.slideIdx,
            segment_index: this.segmentIdx,
            speed: this._currentSpeed(),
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
      this.elapsedMs = this._computeElapsedBefore(this.slideIdx, this.segmentIdx);
      this.renderCurrentSlide(this.revealAll ? null : Math.max(1, this.segmentIdx));
      this._setState("speaking");

      const segments = this._getSegmentsForSlide(this.slideIdx);
      for (let i = this.segmentIdx; i < segments.length; i++) {
        if (myToken !== this.playToken || this.state !== "speaking") return;
        this.segmentIdx = i;
        const seg = segments[i];
        this._revealUpToSegment(i);

        const nextSeg = segments[i + 1];
        if (nextSeg && document.getElementById("useNeuralLive")?.checked) {
          this._prefetchKokoro(nextSeg.spoken_text);
        }

        const cap = document.getElementById("ocCaption");
        if (cap) cap.textContent = seg.raw_text;

        const targetEl = window.PointerEngine ? window.PointerEngine.pointToSegment(seg) : null;
        this.applyAvatarPose(seg.pose || "speak", true, targetEl);

        await this._speakOneText(seg.spoken_text, seg._baseMs || seg.estimated_duration_ms || 2500, myToken);
        if (myToken !== this.playToken || this.state !== "speaking") return;

        await new Promise((r) => {
          this.advanceTimer = setTimeout(r, Math.min(550, seg.pause_ms || 200));
        });
      }

      if (myToken !== this.playToken) return;
      this.applyAvatarPose("appreciate", false, null);
      if (window.PointerEngine) window.PointerEngine.clearHighlight();

      const autoOn = document.getElementById("ocAutoPlay")?.checked;
      if (autoOn && this.slideIdx < this.lesson.slides.length - 1) {
        this._setState("speaking");
        this.advanceTimer = setTimeout(() => {
          if (myToken === this.playToken && this.state === "speaking") {
            this.playFrom(this.slideIdx + 1, 0);
          }
        }, 550);
      } else {
        this._setState(this.slideIdx >= this.lesson.slides.length - 1 ? "completed" : "ready");
        this._persistCheckpoint(this.slideIdx >= this.lesson.slides.length - 1 ? "completed" : "ready");
      }
    }

    goToSlide(targetIdx) {
      if (!this.hasActiveLesson()) return;
      const clamped = Math.max(0, Math.min(this.lesson.slides.length - 1, Number(targetIdx) || 0));
      const wasPausedOrStopped = this.state === "paused" || this.state === "stopped";
      this.cancelAllAudio();
      if (window.PointerEngine) window.PointerEngine.clearHighlight();
      this.slideIdx = clamped;
      this.segmentIdx = 0;
      this.elapsedMs = this._computeElapsedBefore(clamped, 0);
      this.renderCurrentSlide(null);
      this._persistCheckpoint(wasPausedOrStopped ? "paused" : "ready");
      if (wasPausedOrStopped) {
        this._setState("paused");
        const cap = document.getElementById("ocCaption");
        if (cap) cap.textContent = `Slide ${clamped + 1} ready (paused) — press Resume or Start.`;
      } else {
        this.playFrom(clamped, 0);
      }
    }

    pause() {
      if (this.state === "speaking" || this.state === "answering") {
        this.cancelAllAudio();
        if (window.PointerEngine) {
          const dot = document.getElementById("ocLaserDot");
          if (dot) dot.classList.remove("ng-laser-pulse");
        }
        this._setState("paused");
        this.applyAvatarPose("listen", false, null);
        this._persistCheckpoint("paused");
      }
    }

    stop() {
      this.cancelAllAudio();
      if (window.PointerEngine) window.PointerEngine.clearHighlight();
      this.segmentIdx = 0;
      this.elapsedMs = this._computeElapsedBefore(this.slideIdx, 0);
      this._setState("stopped");
      const cap = document.getElementById("ocCaption");
      if (cap) cap.textContent = "Playback stopped — press Start to teach this slide.";
      this._persistCheckpoint("stopped");
    }

    repeatSlide() {
      if (!this.hasActiveLesson()) return;
      this.playFrom(this.slideIdx, 0);
    }

    resume() {
      if (!this.hasActiveLesson()) return;
      this.playFrom(this.slideIdx, this.segmentIdx);
    }

    nextSlide() {
      if (!this.hasActiveLesson()) return;
      if (this.slideIdx < this.lesson.slides.length - 1) {
        this.goToSlide(this.slideIdx + 1);
      }
    }

    prevSlide() {
      if (!this.hasActiveLesson()) return;
      if (this.slideIdx > 0) {
        this.goToSlide(this.slideIdx - 1);
      }
    }

    async interruptForQuestion(question) {
      if (!this.hasActiveLesson()) return false;
      this.interruptedAt = { slideIdx: this.slideIdx, segmentIdx: this.segmentIdx };
      this.cancelAllAudio();
      const myToken = ++this.playToken;

      this._setState("answering");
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
      if (qaBody) qaBody.innerHTML = '<p style="color:#e0be6f">Consulting your uploaded course material…</p>';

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
              level: this.lesson.audience_level === "pg" || this.lesson.audience_level === "research" ? "pg" : "ug",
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
                qd.citations.slice(0, 3).map((c) => `[${c.doc_title} · p./Slide ${c.page_or_slide}]`).join("  ");
            }
          }
        } catch {}
      }

      if (!answerText) {
        answerText = `Based on "${sl?.title || "this slide"}": ${(sl?.visible_bullets || []).join("; ")}.`;
      }

      if (qaBody) qaBody.innerHTML = `<div style="white-space:pre-wrap">${escHtml(answerText)}</div>`;
      if (typeof window.renderMathIn === "function" && qaBody) window.renderMathIn(qaBody);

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
