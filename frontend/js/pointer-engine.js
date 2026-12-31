/* Anna GARRF AI — Milestone 6 Synchronized Live Pointer & Highlighting Engine */
(() => {
  class LivePointerEngine {
    constructor() {
      this.currentTargetId = null;
      this.currentBBox = null;
      this.currentSurface = "none";
      this.activeElement = null;
      this._resizeObs = null;
      this.boundReposition = () => this.reposition();
      window.addEventListener("resize", this.boundReposition);
      document.addEventListener("fullscreenchange", () => setTimeout(this.boundReposition, 120));
      window.addEventListener("DOMContentLoaded", () => {
        const board = document.getElementById("ocBoard");
        if (board) {
          board.addEventListener("scroll", this.boundReposition, { passive: true });
          if (typeof ResizeObserver === "function") {
            this._resizeObs = new ResizeObserver(this.boundReposition);
            this._resizeObs.observe(board);
          }
        }
      });
    }

    _els() {
      return {
        board: document.getElementById("ocBoard"),
        dot: document.getElementById("ocLaserDot"),
        canvas: document.getElementById("ocDrawCv"),
        teacher: document.getElementById("ocTeacherStage"),
      };
    }

    _safeMaxX(board, teacher) {
      if (!board) return 300;
      const br = board.getBoundingClientRect();
      let maxX = board.clientWidth - 20;
      if (teacher && teacher.offsetParent !== null) {
        const tr = teacher.getBoundingClientRect();
        if (tr.width > 0 && tr.left > br.left + 80) {
          maxX = Math.min(maxX, Math.max(80, tr.left - br.left - 16));
        }
      }
      return Math.max(60, maxX + board.scrollLeft);
    }

    _renderedImageRect(imgEl) {
      if (!imgEl) return null;
      const er = imgEl.getBoundingClientRect();
      if (er.width <= 0 || er.height <= 0) return null;
      const nw = imgEl.naturalWidth || er.width;
      const nh = imgEl.naturalHeight || er.height;
      const imgAspect = nw / Math.max(1, nh);
      const boxAspect = er.width / Math.max(1, er.height);
      let drawW = er.width;
      let drawH = er.height;
      let offX = 0;
      let offY = 0;
      if (imgAspect > boxAspect) {
        drawH = er.width / Math.max(0.01, imgAspect);
        offY = (er.height - drawH) / 2;
      } else {
        drawW = er.height * imgAspect;
        offX = (er.width - drawW) / 2;
      }
      return {
        left: er.left + offX,
        top: er.top + offY,
        width: drawW,
        height: drawH,
      };
    }

    clearHighlight() {
      document.querySelectorAll(".ng-active-highlight, #ocSlideBody li.active-pt, .ng-chalk-line.active").forEach((el) => {
        el.classList.remove("ng-active-highlight", "active-pt", "active");
      });
      this.activeElement = null;
      this.currentTargetId = null;
      this.currentBBox = null;
      this.currentSurface = "none";
      const { dot, board } = this._els();
      if (dot) dot.style.display = "none";
      const box = board ? board.querySelector("#ngSlideRegionBox") : document.getElementById("ngSlideRegionBox");
      if (box) box.style.display = "none";
      const leftBox = document.getElementById("ocLeftRegionBox");
      if (leftBox) leftBox.style.display = "none";
    }

    _placeLeftSlideBox(bbox) {
      const wrap = document.getElementById("ocCanvasWrap");
      const cv = document.getElementById("ocCv");
      if (!wrap || !cv || !bbox || typeof bbox.x0 !== "number" || typeof bbox.y0 !== "number") return false;
      const wr = wrap.getBoundingClientRect();
      const cr = cv.getBoundingClientRect();
      const cw = cr.width || cv.clientWidth || parseFloat(cv.style.width) || 0;
      const ch = cr.height || cv.clientHeight || parseFloat(cv.style.height) || 0;
      if (cw <= 0 || ch <= 0) return false;
      const offX = cr.left - wr.left;
      const offY = cr.top - wr.top;
      wrap.style.position = "relative";
      let box = document.getElementById("ocLeftRegionBox");
      if (!box) {
        box = document.createElement("div");
        box.id = "ocLeftRegionBox";
        box.style.cssText =
          "display:none;position:absolute;pointer-events:none;z-index:7;border:2.5px solid #ef4444;border-radius:6px;background:rgba(239,68,68,0.12);box-shadow:0 0 12px rgba(239,68,68,0.45);transition:left .28s ease,top .28s ease,width .28s ease,height .28s ease";
        wrap.appendChild(box);
      }
      const x0 = Math.max(0, Math.min(0.95, bbox.x0));
      const y0 = Math.max(0, Math.min(0.95, bbox.y0));
      const x1 = Math.max(x0 + 0.04, Math.min(1.0, bbox.x1 ?? x0 + 0.35));
      const y1 = Math.max(y0 + 0.04, Math.min(1.0, bbox.y1 ?? y0 + 0.18));
      box.style.left = Math.round(offX + x0 * cw) + "px";
      box.style.top = Math.round(offY + y0 * ch) + "px";
      box.style.width = Math.max(18, Math.round((x1 - x0) * cw)) + "px";
      box.style.height = Math.max(14, Math.round((y1 - y0) * ch)) + "px";
      box.style.display = "block";
      // Hide right-board dot so surfaces never show contradictory pointers
      const { dot, board } = this._els();
      if (dot) dot.style.display = "none";
      const rBox = board ? board.querySelector("#ngSlideRegionBox") : null;
      if (rBox) rBox.style.display = "none";
      return true;
    }

    _placeRegionBox(left, top, width, height) {
      const { board } = this._els();
      if (!board) return;
      let box = board.querySelector("#ngSlideRegionBox");
      if (!box) {
        box = document.createElement("div");
        box.id = "ngSlideRegionBox";
        box.style.cssText =
          "display:none;position:absolute;pointer-events:none;z-index:8;border:2px solid #E8D3A5;border-radius:6px;background:rgba(196,164,107,0.14);box-shadow:0 0 12px rgba(232,211,165,0.45);transition:left .32s ease,top .32s ease,width .32s ease,height .32s ease";
        board.appendChild(box);
      }
      box.style.display = "block";
      box.style.left = Math.round(left) + "px";
      box.style.top = Math.round(top) + "px";
      box.style.width = Math.max(18, Math.round(width)) + "px";
      box.style.height = Math.max(14, Math.round(height)) + "px";
    }

    _placeDot(x, y) {
      const { board, dot, teacher } = this._els();
      if (!board || !dot) return;
      const maxX = this._safeMaxX(board, teacher);
      const maxY = Math.max(24, Math.max(board.clientHeight, board.scrollHeight) - 18);
      const safeX = Math.max(12, Math.min(maxX, Math.round(x)));
      const safeY = Math.max(12, Math.min(maxY, Math.round(y)));
      dot.style.display = "block";
      dot.style.transition = "left 0.34s cubic-bezier(.22,.8,.32,1), top 0.34s cubic-bezier(.22,.8,.32,1)";
      dot.style.left = safeX + "px";
      dot.style.top = safeY + "px";
      dot.classList.add("ng-laser-pulse");
    }

    _findElement(board, elementId) {
      if (!board || !elementId) return null;
      const escaped = window.CSS && CSS.escape ? CSS.escape(elementId) : elementId;
      let el =
        board.querySelector(`[data-el-id="${escaped}"]`) ||
        document.getElementById(elementId);

      if (!el && /^bullet-(\d+)$/.test(elementId)) {
        const idx = RegExp.$1;
        el = board.querySelector(`li[data-b="${idx}"]`);
      }
      if (!el && /_b(\d+)$/.test(elementId)) {
        const idx = Math.max(0, Number(RegExp.$1) - 1);
        el = board.querySelector(`li[data-b="${idx}"]`);
      }
      if (!el && /_heading$/.test(elementId)) {
        el = document.getElementById("ocSlideTitle");
      }
      if (!el && /_ex\d+$/.test(elementId)) {
        el = document.getElementById("ocEnrichBox");
      }
      if (!el && /_diag\d+$/.test(elementId)) {
        el = board.querySelector('[data-el-id$="_diag1"], [data-el-id="diagram-0"]');
      }
      if (!el && /_img\d+$/.test(elementId)) {
        el = board.querySelector(".ng-img-card, [data-el-id*='_img']");
      }
      return el;
    }

    pointToElement(elementId, bbox = null) {
      const { board } = this._els();
      if (!board || (!elementId && !bbox)) {
        this.clearHighlight();
        return null;
      }
      // Only target the right-board PPTX preview if the left source viewer is hidden
      const mainEl = document.getElementById("ocMain");
      const leftHidden = !mainEl || mainEl.classList.contains("no-src");
      const pptxImg = leftHidden ? board.querySelector("img.ng-pptx-slide-img") : null;
      if (pptxImg && bbox && typeof bbox.x0 === "number" && typeof bbox.y0 === "number") {
        this.currentTargetId = elementId || "pptx-region";
        this.currentBBox = bbox;
        this.activeElement = pptxImg;
        this.pointToNormalizedBox(bbox);
        return pptxImg;
      }

      const el = elementId ? this._findElement(board, elementId) : null;
      if (!el) {
        if (bbox) {
          this.pointToNormalizedBox(bbox);
          return board;
        }
        this.clearHighlight();
        return null;
      }

      document.querySelectorAll(".ng-active-highlight, #ocSlideBody li.active-pt").forEach((node) => {
        node.classList.remove("ng-active-highlight", "active-pt");
      });
      const rBoxEl = board.querySelector("#ngSlideRegionBox");
      if (rBoxEl) rBoxEl.style.display = "none";

      this.currentTargetId = elementId;
      this.currentBBox = bbox || null;
      this.activeElement = el;
      el.classList.add("ng-active-highlight");
      if (el.tagName === "LI") el.classList.add("active-pt");

      const br = board.getBoundingClientRect();
      const er0 = el.getBoundingClientRect();
      if (er0.top < br.top + 4 || er0.bottom > br.bottom - 4) {
        try {
          el.scrollIntoView({ block: "nearest", behavior: "smooth" });
        } catch {}
      }

      const er = el.getBoundingClientRect();
      const imgInside = el.matches("img.ng-board-img") ? el : el.querySelector("img.ng-board-img");
      if (imgInside) {
        const rBox = this._renderedImageRect(imgInside);
        if (rBox) {
          if (bbox && typeof bbox.x0 === "number" && typeof bbox.x1 === "number" && typeof bbox.y0 === "number" && typeof bbox.y1 === "number") {
            const xL = rBox.left - br.left + board.scrollLeft + Math.max(0, bbox.x0) * rBox.width;
            const yT = rBox.top - br.top + board.scrollTop + Math.max(0, bbox.y0) * rBox.height;
            const bW = Math.max(18, (Math.min(1, bbox.x1) - Math.max(0, bbox.x0)) * rBox.width);
            const bH = Math.max(14, (Math.min(1, bbox.y1) - Math.max(0, bbox.y0)) * rBox.height);
            this._placeRegionBox(xL, yT, bW, bH);
            this._placeDot(xL + Math.min(16, bW * 0.12), yT + bH * 0.5);
          } else {
            const rxRatio = 0.5;
            const ryRatio = 0.45;
            this._placeDot(
              rBox.left - br.left + board.scrollLeft + rxRatio * rBox.width,
              rBox.top - br.top + board.scrollTop + ryRatio * rBox.height
            );
          }
          return el;
        }
      }

      const relX = er.left - br.left + board.scrollLeft + Math.min(22, Math.max(10, er.width * 0.12));
      const relY = er.top - br.top + board.scrollTop + er.height * 0.5;
      this._placeDot(relX, relY);
      return el;
    }

    pointToNormalizedBox(bbox) {
      const { board } = this._els();
      if (!board || !bbox) return;
      this.currentBBox = bbox;
      const activeImg =
        board.querySelector("img.ng-pptx-slide-img") ||
        board.querySelector(".ng-active-highlight img.ng-board-img") ||
        board.querySelector("img.ng-board-img");
      if (activeImg) {
        const br = board.getBoundingClientRect();
        const rBox = this._renderedImageRect(activeImg);
        if (rBox) {
          const x0 = Math.max(0, Math.min(0.95, Number(bbox.x0 ?? 0.25)));
          const y0 = Math.max(0, Math.min(0.95, Number(bbox.y0 ?? 0.25)));
          const x1 = Math.max(x0 + 0.04, Math.min(1.0, Number(bbox.x1 ?? x0 + 0.35)));
          const y1 = Math.max(y0 + 0.04, Math.min(1.0, Number(bbox.y1 ?? y0 + 0.2)));
          const boxLeft = rBox.left - br.left + board.scrollLeft + x0 * rBox.width;
          const boxTop = rBox.top - br.top + board.scrollTop + y0 * rBox.height;
          const boxW = (x1 - x0) * rBox.width;
          const boxH = (y1 - y0) * rBox.height;
          this._placeRegionBox(boxLeft, boxTop, boxW, boxH);
          this._placeDot(boxLeft + Math.min(18, boxW * 0.1), boxTop + boxH * 0.5);
          return;
        }
      }

      const cxRatio = typeof bbox.x0 === "number" && typeof bbox.x1 === "number"
        ? (bbox.x0 + bbox.x1) / 2
        : 0.5;
      const cyRatio = typeof bbox.y0 === "number" && typeof bbox.y1 === "number"
        ? (bbox.y0 + bbox.y1) / 2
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
      const surface = seg.pointer_surface || (seg.target_element_id ? "board" : "none");
      const nextTarget = seg.target_element_id || null;
      const nextBBox = seg.bbox || null;

      // Explicit "none" surface or no reliable target -> hide both pointers cleanly
      if (surface === "none") {
        this.clearHighlight();
        return null;
      }

      // Coordinated LEFT presentation surface highlight (when source viewer is open & bbox validated)
      if (surface === "slide" && nextBBox && typeof nextBBox.x0 === "number") {
        const mainEl = document.getElementById("ocMain");
        if (mainEl && !mainEl.classList.contains("no-src")) {
          document.querySelectorAll(".ng-active-highlight, #ocSlideBody li.active-pt").forEach((node) => {
            node.classList.remove("ng-active-highlight", "active-pt");
          });
          if (this._placeLeftSlideBox(nextBBox)) {
            this.currentSurface = "slide";
            this.currentTargetId = nextTarget;
            this.currentBBox = nextBBox;
            this.activeElement = document.getElementById("ocCv");
            return this.activeElement;
          }
        }
      }

      // Clear left-side highlight when pointing on the right progressive chalkboard
      const leftBox = document.getElementById("ocLeftRegionBox");
      if (leftBox) leftBox.style.display = "none";

      // Prefer the active progressively-written chalkboard line when segment has a board_note
      const segIdx = typeof seg.segment_index === "number" ? seg.segment_index : null;
      const board = document.getElementById("ocBoard");
      const chalkEl = segIdx !== null && board ? board.querySelector(`.ng-chalk-line[data-seg-idx="${segIdx}"]`) : null;
      if (chalkEl && surface === "board") {
        this.currentSurface = "board";
        this.currentTargetId = nextTarget;
        this.currentBBox = nextBBox;
        this.activeElement = chalkEl;
        chalkEl.classList.add("active");
        const br = board.getBoundingClientRect();
        const er = chalkEl.getBoundingClientRect();
        this._placeDot(Math.max(14, er.left - br.left + board.scrollLeft - 10), er.top - br.top + board.scrollTop + Math.min(18, er.height * 0.5));
        return chalkEl;
      }

      if (!nextTarget && !nextBBox) {
        this.clearHighlight();
        return null;
      }

      if (
        this.currentSurface === "board" &&
        nextTarget === this.currentTargetId &&
        JSON.stringify(nextBBox) === JSON.stringify(this.currentBBox) &&
        this.activeElement
      ) {
        this.reposition();
        return this.activeElement;
      }
      this.currentSurface = "board";
      this.currentTargetId = nextTarget;
      this.currentBBox = nextBBox;

      let el = null;
      if (nextTarget || nextBBox) {
        el = this.pointToElement(nextTarget, nextBBox);
      }
      return el;
    }

    reposition() {
      if (this.currentSurface === "slide" && this.currentBBox) {
        this._placeLeftSlideBox(this.currentBBox);
        return;
      }
      if (this.currentSurface === "none") return;
      if (this.activeElement && this.activeElement.classList?.contains("ng-chalk-line")) {
        const { board } = this._els();
        if (board && board.contains(this.activeElement)) {
          const br = board.getBoundingClientRect();
          const er = this.activeElement.getBoundingClientRect();
          this._placeDot(Math.max(14, er.left - br.left + board.scrollLeft - 10), er.top - br.top + board.scrollTop + Math.min(18, er.height * 0.5));
          return;
        }
      }
      if (this.currentTargetId) {
        const el = this.pointToElement(this.currentTargetId, this.currentBBox);
        if (el) return;
      }
      if (this.currentBBox) {
        this.pointToNormalizedBox(this.currentBBox);
      }
    }
  }

  window.PointerEngine = new LivePointerEngine();
})();
