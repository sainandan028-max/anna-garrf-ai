/* Anna GARRF AI — Surface-Aware Semantic Live Pointer & Highlighting Engine */
(() => {
  class LivePointerEngine {
    constructor() {
      this.currentTargetId = null;
      this.currentBBox = null;
      this.currentSurface = "none";
      this.activeElement = null;
      this.rafId = null;
      this.resizeObserver = null;
      this.boundReposition = () => this.scheduleReposition();
      window.addEventListener("resize", this.boundReposition);
      document.addEventListener("fullscreenchange", this.boundReposition);
      window.addEventListener("DOMContentLoaded", () => {
        const board = document.getElementById("ocBoard");
        if (board) {
          board.addEventListener("scroll", this.boundReposition, { passive: true });
          if (typeof ResizeObserver !== "undefined") {
            this.resizeObserver = new ResizeObserver(() => this.scheduleReposition());
            this.resizeObserver.observe(board);
            const stage = document.getElementById("ocStageRow");
            if (stage) this.resizeObserver.observe(stage);
          }
        }
      });
    }

    _els() {
      return {
        board: document.getElementById("ocBoard"),
        dot: document.getElementById("ocLaserDot"),
        sourcePreview: document.getElementById("ocGeneratedPreview"),
      };
    }

    clearHighlight() {
      document
        .querySelectorAll(".ng-active-highlight, .ng-slide-source-active, #ocSlideBody li.active-pt")
        .forEach((el) => {
          el.classList.remove("ng-active-highlight", "ng-slide-source-active", "active-pt");
        });
      this.activeElement = null;
      this.currentTargetId = null;
      this.currentBBox = null;
      this.currentSurface = "none";
      const { dot } = this._els();
      if (dot) {
        dot.style.display = "none";
        dot.classList.remove("ng-laser-pulse");
      }
    }

    _relativeCoordsInBoard(el, board) {
      // Compute coordinates at the left margin of the element so the red dot points cleanly without covering text
      const br = board.getBoundingClientRect();
      const er = el.getBoundingClientRect();
      if (er.width === 0 && er.height === 0) return null;
      const isHeading = el.id === "ocSlideTitle" || el.tagName === "H2" || el.tagName === "H3";
      const x = isHeading
        ? er.left - br.left + board.scrollLeft - 14
        : er.left - br.left + board.scrollLeft - 12;
      const y = er.top - br.top + board.scrollTop + Math.min(Math.max(12, er.height * 0.5), Math.max(14, er.height - 8));
      return { x: Math.max(10, x), y };
    }

    _placeDot(x, y) {
      const { board, dot } = this._els();
      if (!board || !dot) return;
      const maxX = Math.max(24, board.scrollWidth - 16);
      const maxY = Math.max(24, board.scrollHeight - 16);
      const safeX = Math.max(10, Math.min(maxX, Math.round(x)));
      const safeY = Math.max(10, Math.min(maxY, Math.round(y)));
      dot.style.display = "block";
      dot.style.transition = "left 0.28s cubic-bezier(.22,.8,.32,1), top 0.28s cubic-bezier(.22,.8,.32,1)";
      dot.style.left = safeX + "px";
      dot.style.top = safeY + "px";
      dot.classList.add("ng-laser-pulse");
    }

    _findElementIn(container, elementId) {
      if (!container || !elementId) return null;
      const escaped = window.CSS && CSS.escape ? CSS.escape(elementId) : elementId;
      let el = container.querySelector(`[data-el-id="${escaped}"]`);
      if (!el && /_b(\d+)$/.test(elementId)) {
        const idx = Math.max(0, Number(RegExp.$1) - 1);
        el = container.querySelector(`[data-el-id="bullet-${idx}"]`) || container.querySelector(`li[data-b="${idx}"]`);
      }
      if (!el && /^bullet-(\d+)$/.test(elementId)) {
        el = container.querySelector(`li[data-b="${RegExp.$1}"]`);
      }
      if (!el && /_heading$/.test(elementId)) {
        el = container.querySelector(`[data-el-id="slide-title"]`) || document.getElementById("ocSlideTitle");
      }
      if (!el && /_ex(\d+)$/.test(elementId)) {
        el = container.querySelector(`[data-el-id="example-box"]`) || document.getElementById("ocEnrichBox");
      }
      if (!el && /_eq(\d+)$/.test(elementId)) {
        el = container.querySelector(`.ng-eq-card`);
      }
      return el;
    }

    pointToElement(elementId, surface = "board") {
      const { board, dot, sourcePreview } = this._els();
      if (!elementId || surface === "none") {
        this.clearHighlight();
        return null;
      }

      // Clear prior highlights on both surfaces to avoid contradictory highlighting
      document
        .querySelectorAll(".ng-active-highlight, .ng-slide-source-active, #ocSlideBody li.active-pt")
        .forEach((node) => {
          node.classList.remove("ng-active-highlight", "ng-slide-source-active", "active-pt");
        });

      // Surface = "slide": highlight matching left-side presentation preview card, hide blackboard dot
      if (surface === "slide" && sourcePreview && sourcePreview.style.display !== "none") {
        const sEl = this._findElementIn(sourcePreview, elementId);
        if (sEl) {
          this.currentSurface = "slide";
          this.currentTargetId = elementId;
          this.activeElement = sEl;
          sEl.classList.add("ng-slide-source-active");
          try {
            sEl.scrollIntoView({ block: "nearest", behavior: "auto" });
          } catch {}
          if (dot) dot.style.display = "none";
          return sEl;
        }
      }

      if (!board) return null;
      const el = this._findElementIn(board, elementId);
      if (!el || el.classList.contains("ng-chalk-hidden")) {
        if (dot) dot.style.display = "none";
        return null;
      }

      this.currentSurface = "board";
      this.currentTargetId = elementId;
      this.activeElement = el;
      el.classList.add("ng-active-highlight");
      if (el.tagName === "LI") el.classList.add("active-pt");

      // Scroll synchronously (instant) so bounding rect immediately matches final position
      try {
        el.scrollIntoView({ block: "nearest", behavior: "auto" });
      } catch {}

      const coords = this._relativeCoordsInBoard(el, board);
      if (coords) {
        this._placeDot(coords.x, coords.y);
      } else if (dot) {
        dot.style.display = "none";
      }
      return el;
    }

    pointToNormalizedBox(bbox) {
      const { board, dot } = this._els();
      if (!board || !bbox) {
        if (dot) dot.style.display = "none";
        return;
      }
      this.currentSurface = "board";
      this.currentBBox = bbox;
      const cxRatio =
        typeof bbox.x0 === "number" && typeof bbox.x1 === "number"
          ? Math.max(0.05, Math.min(0.95, (bbox.x0 + bbox.x1) / 2))
          : 0.5;
      const cyRatio =
        typeof bbox.y0 === "number" && typeof bbox.y1 === "number"
          ? Math.max(0.05, Math.min(0.95, (bbox.y0 + bbox.y1) / 2))
          : 0.45;
      const w = Math.max(200, board.clientWidth);
      const h = Math.max(200, board.clientHeight);
      this._placeDot(cxRatio * w + board.scrollLeft, cyRatio * h + board.scrollTop);
    }

    pointToSegment(seg) {
      if (!seg) {
        this.clearHighlight();
        return null;
      }
      const surface = seg.surface || (seg.target_kind === "image" ? "slide" : "board");
      if (surface === "none" || seg.target_kind === "none" || (!seg.target_element_id && !seg.bbox)) {
        this.clearHighlight();
        return null;
      }
      this.currentTargetId = seg.target_element_id || null;
      this.currentBBox = seg.bbox || null;

      let el = null;
      if (seg.target_element_id) {
        el = this.pointToElement(seg.target_element_id, surface);
      }
      if (!el && seg.bbox && surface !== "none") {
        this.pointToNormalizedBox(seg.bbox);
      } else if (!el) {
        this.clearHighlight();
      }
      return el;
    }

    scheduleReposition() {
      if (this.rafId) return;
      this.rafId = requestAnimationFrame(() => {
        this.rafId = null;
        this.reposition();
      });
    }

    reposition() {
      if (this.currentSurface === "none") return;
      const { board, dot } = this._els();
      if (!board || !dot || dot.style.display === "none") return;
      if (this.currentTargetId && this.currentSurface === "board") {
        const el = this._findElementIn(board, this.currentTargetId);
        if (el && !el.classList.contains("ng-chalk-hidden")) {
          const coords = this._relativeCoordsInBoard(el, board);
          if (coords) {
            dot.style.transition = "none";
            this._placeDot(coords.x, coords.y);
            return;
          }
        }
      }
      if (this.currentBBox && this.currentSurface === "board") {
        this.pointToNormalizedBox(this.currentBBox);
      }
    }
  }

  window.PointerEngine = new LivePointerEngine();
})();
