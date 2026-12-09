/* Anna GARRF AI — Milestone 6 Synchronized Live Pointer & Highlighting Engine */
(() => {
  class LivePointerEngine {
    constructor() {
      this.currentTargetId = null;
      this.currentBBox = null;
      this.activeElement = null;
      this.boundReposition = () => this.reposition();
      window.addEventListener("resize", this.boundReposition);
      window.addEventListener("DOMContentLoaded", () => {
        const board = document.getElementById("ocBoard");
        if (board) {
          board.addEventListener("scroll", this.boundReposition, { passive: true });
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
      document.querySelectorAll(".ng-active-highlight, #ocSlideBody li.active-pt").forEach((el) => {
        el.classList.remove("ng-active-highlight", "active-pt");
      });
      this.activeElement = null;
      this.currentTargetId = null;
      this.currentBBox = null;
      const { dot } = this._els();
      if (dot) dot.style.display = "none";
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
      if (!board || !elementId) return null;
      const el = this._findElement(board, elementId);
      if (!el) return null;

      document.querySelectorAll(".ng-active-highlight, #ocSlideBody li.active-pt").forEach((node) => {
        node.classList.remove("ng-active-highlight", "active-pt");
      });

      this.currentTargetId = elementId;
      this.activeElement = el;
      el.classList.add("ng-active-highlight");
      if (el.tagName === "LI") el.classList.add("active-pt");

      const br = board.getBoundingClientRect();
      const er0 = el.getBoundingClientRect();
      // Scroll only if genuinely clipped outside the visible chalkboard viewport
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
          const rxRatio = bbox && typeof bbox.x0 === "number" && typeof bbox.x1 === "number"
            ? Math.min(0.85, Math.max(0.15, (bbox.x0 + bbox.x1) / 2))
            : 0.5;
          const ryRatio = bbox && typeof bbox.y0 === "number" && typeof bbox.y1 === "number"
            ? Math.min(0.85, Math.max(0.15, (bbox.y0 + bbox.y1) / 2))
            : 0.5;
          const px = rBox.left - br.left + board.scrollLeft + rxRatio * rBox.width;
          const py = rBox.top - br.top + board.scrollTop + ryRatio * rBox.height;
          this._placeDot(px, py);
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
      const activeImg = board.querySelector(".ng-active-highlight img.ng-board-img") || board.querySelector("img.ng-board-img");
      if (activeImg) {
        const br = board.getBoundingClientRect();
        const rBox = this._renderedImageRect(activeImg);
        if (rBox) {
          const cxRatio = typeof bbox.x0 === "number" && typeof bbox.x1 === "number"
            ? (bbox.x0 + bbox.x1) / 2
            : 0.5;
          const cyRatio = typeof bbox.y0 === "number" && typeof bbox.y1 === "number"
            ? (bbox.y0 + bbox.y1) / 2
            : 0.45;
          this._placeDot(
            rBox.left - br.left + board.scrollLeft + Math.min(0.9, Math.max(0.1, cxRatio)) * rBox.width,
            rBox.top - br.top + board.scrollTop + Math.min(0.9, Math.max(0.1, cyRatio)) * rBox.height
          );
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
      if (!seg) return null;
      this.currentTargetId = seg.target_element_id || null;
      this.currentBBox = seg.bbox || null;

      let el = null;
      if (seg.target_element_id) {
        el = this.pointToElement(seg.target_element_id, seg.bbox || null);
      }
      if (!el && seg.bbox) {
        this.pointToNormalizedBox(seg.bbox);
      }
      return el;
    }

    reposition() {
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
