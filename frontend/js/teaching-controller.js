/* Anna GARRF AI — Milestone 5 & 6 Continuous Teaching, Avatar Sync & Student Q&A State Machine */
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

  function renderChartSvg(chart) {
    if (!chart || !Array.isArray(chart.categories) || !chart.categories.length) return "";
    const vals = (chart.values || []).map((v) => Number(v) || 0);
    const maxV = Math.max(1, ...vals.map((v) => Math.abs(v)));
    const w = 360;
    const h = 165;
    const padL = 32;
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
      <div class="ng-visual-card" data-el-id="chart-0">
        <div class="ng-visual-title">📊 ${escHtml(chart.title || chart.series_name || "Data Chart")}</div>
        <svg viewBox="0 0 ${w} ${h}" style="width:100%;max-height:190px;display:block">
          <line x1="${padL}" y1="16" x2="${padL}" y2="${16 + innerH}" stroke="#64748b" stroke-width="1"/>
          <line x1="${padL}" y1="${16 + innerH}" x2="${w - 8}" y2="${16 + innerH}" stroke="#64748b" stroke-width="1"/>
          ${shapes}
          ${labels}
        </svg>
      </div>`;
  }

  class AnnaTeachingController {
    constructor() {
      this.state = "idle"; // idle | preparing | speaking | paused | listening | answering | transitioning | completed | error
      this.lesson = null;
      this.preparedSlides = [];
      this.slideIdx = 0;
      this.segmentIdx = 0;
      this.playToken = 0;
      this.activeAudio = null;
      this.advanceTimer = null;
      this.silentTimer = null;
      this.prefetchCache = new Map();
      this.interruptedAt = null;
    }

    _setState(next) {
      this.state = next;
      const badge = document.getElementById("ocStatus");
      if (badge) {
        const labels = {
          idle: "Ready",
          preparing: "Preparing lesson narration…",
          speaking: "Prof. Anna Teaching…",
          paused: "Paused",
          listening: "Listening to student question…",
          answering: "Answering student question…",
          transitioning: "Next slide…",
          completed: "✔ Class finished",
          error: "Playback notice",
        };
        badge.textContent = labels[next] || next;
      }
      document.body.dataset.ngPlaybackState = next;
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

    cancelAllAudio() {
      this.playToken++;
      clearTimeout(this.advanceTimer);
      clearTimeout(this.silentTimer);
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
        // Sync baseline speech token cleanly without touching OC state unexpectedly
        window.speakTok = (window.speakTok || 0) + 1;
      }
      this.applyAvatarPose("idle", false, null);
    }

    hasActiveLesson() {
      return Boolean(this.lesson && Array.isArray(this.lesson.slides) && this.lesson.slides.length > 0);
    }

    async loadLesson(lesson, sessionId) {
      this.cancelAllAudio();
      this.lesson = lesson;
      this.sessionId = sessionId;
      this.slideIdx = 0;
      this.segmentIdx = 0;
      this.prefetchCache.clear();
      this._setState("preparing");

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

      this._syncLegacyOCSlides();
      this._setState("idle");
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
    }

    openClassroomAndStart(startTeaching = true) {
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
        sb.textContent = isIndian ? "🇮🇳 Indian Classroom Style" : "🌍 International Academic Style";
      }
      const mb = document.getElementById("ocModelUsedBadge");
      if (mb && typeof window.activeAiLabel === "function") {
        mb.textContent = window.activeAiLabel();
      }
      ov.classList.add("on");
      if (typeof window.triggerTeacherEntrance === "function") {
        window.triggerTeacherEntrance();
      }
      this.renderCurrentSlide();
      if (startTeaching) {
        setTimeout(() => this.playFrom(this.slideIdx, 0), 950);
      }
    }

    renderCurrentSlide() {
      if (!this.hasActiveLesson()) return;
      const sl = this.lesson.slides[this.slideIdx];
      if (!sl) return;
      if (window.OC) window.OC.idx = this.slideIdx;
      if (window.PointerEngine) window.PointerEngine.clearHighlight();

      const total = this.lesson.slides.length;
      const titleEl = document.getElementById("ocSlideTitle");
      if (titleEl) {
        titleEl.textContent = sl.title;
        titleEl.setAttribute("data-el-id", "slide-title");
      }
      const metaEl = document.getElementById("ocSlideMeta");
      if (metaEl) {
        metaEl.textContent = `${sl.layout_type.replace(/_/g, " ")} · Refs p.${(sl.source_refs || [1]).join(", ")} · Slide ${this.slideIdx + 1}/${total}`;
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

      const bodyEl = document.getElementById("ocSlideBody");
      if (bodyEl) {
        const bulletsHtml = (sl.visible_bullets || [])
          .map((b, i) => `<li data-b="${i}" data-el-id="bullet-${i}">${escHtml(b)}</li>`)
          .join("");

        let visualsHtml = "";
        (sl.visual_elements || []).forEach((ve, i) => {
          const id = ve.element_id || `ve-${i}`;
          if (ve.kind === "equation") {
            visualsHtml += `<div class="ng-visual-card ng-eq-card" data-el-id="${escHtml(id)}"><div class="ng-visual-title">∑ ${escHtml(ve.title || "Equation")}</div><div class="ng-eq-math">${escHtml(ve.content)}</div></div>`;
          } else if (ve.kind === "table" && ve.rows && ve.rows.length) {
            const rowsHtml = ve.rows
              .map((r, rIdx) => `<tr>${r.map((c) => (rIdx === 0 ? `<th>${escHtml(c)}</th>` : `<td>${escHtml(c)}</td>`)).join("")}</tr>`)
              .join("");
            visualsHtml += `<div class="ng-visual-card" data-el-id="${escHtml(id)}"><div class="ng-visual-title">📋 ${escHtml(ve.title || "Table")}</div><table class="ng-table">${rowsHtml}</table></div>`;
          } else {
            visualsHtml += `<div class="ng-visual-card" data-el-id="${escHtml(id)}"><div class="ng-visual-title">${escHtml(ve.title || ve.kind)}</div><div>${escHtml(ve.content)}</div></div>`;
          }
        });

        if (sl.diagram_nodes && sl.diagram_nodes.length) {
          const nodes = sl.diagram_nodes
            .map((n, i) => `<span class="ng-flow-node" data-el-id="node-${i}">${escHtml(n)}</span>${i < sl.diagram_nodes.length - 1 ? '<span class="ng-flow-arrow">→</span>' : ""}`)
            .join("");
          visualsHtml += `<div class="ng-visual-card" data-el-id="diagram-0"><div class="ng-visual-title">🔀 Concept Flow</div><div class="ng-flow-row">${nodes}</div></div>`;
        }

        if (sl.chart_spec) {
          visualsHtml += renderChartSvg(sl.chart_spec);
        }

        if (!visualsHtml && sl.equations && sl.equations.length) {
          visualsHtml += sl.equations
            .map((eq, i) => `<div class="ng-visual-card ng-eq-card" data-el-id="eq-${i + 1}"><div class="ng-visual-title">∑ Equation ${i + 1}</div><div class="ng-eq-math">${escHtml(eq)}</div></div>`)
            .join("");
        }

        bodyEl.innerHTML =
          `<div class="slide-grid${visualsHtml ? " has-img" : ""}">` +
          `<div><ul>${bulletsHtml}</ul></div>` +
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
          enrichEl.setAttribute("data-el-id", "example-box");
          enrichEl.innerHTML = `<b>🌍 Practical Application:</b> ${escHtml(sl.practical_example)}`;
        } else {
          enrichEl.style.display = "none";
        }
      }

      const tipEl = document.getElementById("ocTipBox");
      if (tipEl) {
        if (sl.understanding_question) {
          tipEl.style.display = "block";
          tipEl.setAttribute("data-el-id", "quiz-box");
          tipEl.innerHTML = `<b>❓ Check Yourself:</b> ${escHtml(sl.understanding_question)}`;
        } else {
          tipEl.style.display = "none";
        }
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
          estimated_duration_ms: 2800,
          pause_ms: 250,
          target_element_id: "slide-title",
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
      const rate = Number(document.getElementById("rate")?.value || 1.0);
      const useNeural = document.getElementById("useNeuralLive")?.checked;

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
              resolve();
            };
            const u = new SpeechSynthesisUtterance(spokenText);
            u.rate = rate;
            const voiceIdx = Number(document.getElementById("voice")?.value ?? -1);
            if (Array.isArray(window.voices) && window.voices[voiceIdx]) {
              u.voice = window.voices[voiceIdx];
              u.lang = u.voice.lang;
            }
            const safety = setTimeout(finish, Math.max(3000, Math.min(22000, estMs + 2500)));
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

      // Deterministic visual pacing fallback (e.g. muted browser or headless test environment)
      await new Promise((resolve) => {
        this.silentTimer = setTimeout(resolve, Math.min(1800, Math.max(500, estMs * 0.3)));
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
      this.renderCurrentSlide();
      this._setState("speaking");

      const segments = this._getSegmentsForSlide(this.slideIdx);
      for (let i = this.segmentIdx; i < segments.length; i++) {
        if (myToken !== this.playToken || this.state === "paused") return;
        this.segmentIdx = i;
        const seg = segments[i];

        const nextSeg = segments[i + 1];
        if (nextSeg && document.getElementById("useNeuralLive")?.checked) {
          this._prefetchKokoro(nextSeg.spoken_text);
        }
        // In balanced/quick_start/fully_prepared, pre-warm first segment of upcoming slide cleanly
        if (i === 0 && this.slideIdx + 1 < this.lesson.slides.length && document.getElementById("useNeuralLive")?.checked) {
          const nextSlideSegs = this._getSegmentsForSlide(this.slideIdx + 1);
          if (nextSlideSegs[0]) this._prefetchKokoro(nextSlideSegs[0].spoken_text);
        }

        const cap = document.getElementById("ocCaption");
        if (cap) cap.textContent = "🔊 " + seg.raw_text;

        const targetEl = window.PointerEngine ? window.PointerEngine.pointToSegment(seg) : null;
        this.applyAvatarPose(seg.pose || "speak", true, targetEl);

        await this._speakOneText(seg.spoken_text, seg.estimated_duration_ms || 2500, myToken);
        if (myToken !== this.playToken || this.state === "paused") return;

        await new Promise((r) => {
          this.advanceTimer = setTimeout(r, Math.min(600, seg.pause_ms || 200));
        });
      }

      if (myToken !== this.playToken) return;
      this.applyAvatarPose("appreciate", false, null);
      if (window.PointerEngine) window.PointerEngine.clearHighlight();
      this._persistCheckpoint("completed");

      const autoOn = document.getElementById("ocAutoPlay")?.checked;
      if (autoOn && this.slideIdx < this.lesson.slides.length - 1) {
        this._setState("transitioning");
        this.advanceTimer = setTimeout(() => {
          if (myToken === this.playToken) {
            this.playFrom(this.slideIdx + 1, 0);
          }
        }, 700);
      } else {
        this._setState(this.slideIdx >= this.lesson.slides.length - 1 ? "completed" : "idle");
      }
    }

    pause() {
      if (this.state === "speaking" || this.state === "transitioning") {
        this.cancelAllAudio();
        this._setState("paused");
        this.applyAvatarPose("listen", false, null);
        this._persistCheckpoint("paused");
      }
    }

    resume() {
      if (!this.hasActiveLesson()) return;
      this.playFrom(this.slideIdx, this.segmentIdx);
    }

    stop() {
      this.cancelAllAudio();
      this.segmentIdx = 0;
      const cap = document.getElementById("ocCaption");
      if (cap) cap.textContent = "";
      this._setState("idle");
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
            ? `👶 Simpler Explanation — ${sl?.title || "Current Slide"}`
            : `🔬 Detailed Explanation — ${sl?.title || "Current Slide"}`;
      }
      if (qaBody) qaBody.innerHTML = '<p style="color:#93c5fd">Preparing tailored explanation…</p>';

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

    nextSlide() {
      if (!this.hasActiveLesson()) return;
      if (this.slideIdx < this.lesson.slides.length - 1) {
        this.playFrom(this.slideIdx + 1, 0);
      }
    }

    prevSlide() {
      if (!this.hasActiveLesson()) return;
      if (this.slideIdx > 0) {
        this.playFrom(this.slideIdx - 1, 0);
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
      if (qaTitle) qaTitle.textContent = "❓ Student Question — " + question.slice(0, 64);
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

      if (qaBody) qaBody.innerHTML = `<div style="white-space:pre-wrap">${escHtml(answerText)}</div>`;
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
