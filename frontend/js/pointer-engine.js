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
      const { board, dot } = this._els();
      if (!board || !dot) return;
      const safeX = Math.max(10, Math.min(Math.max(20, board.scrollWidth - 18), Math.round(x)));
      const safeY = Math.max(10, Math.min(Math.max(20, board.scrollHeight - 18), Math.round(y)));
      dot.style.display = "block";
      dot.style.transition = "left 0.34s cubic-bezier(.22,.8,.32,1), top 0.34s cubic-bezier(.22,.8,.32,1)";
      dot.style.left = safeX + "px";
      dot.style.top = safeY + "px";
      dot.classList.add("ng-laser-pulse");
    }

    pointToElement(elementId) {
      const { board } = this._els();
      if (!board || !elementId) return null;
      const escaped = window.CSS && CSS.escape ? CSS.escape(elementId) : elementId;
      let el =
        board.querySelector(`[data-el-id="${escaped}"]`) ||
        document.getElementById(elementId);

      if (!el && /^bullet-(\d+)$/.test(elementId)) {
        const idx = RegExp.$1;
        el = board.querySelector(`li[data-b="${idx}"]`);
      }
      if (!el) return null;

      document.querySelectorAll(".ng-active-highlight, #ocSlideBody li.active-pt").forEach((node) => {
        node.classList.remove("ng-active-highlight", "active-pt");
      });

      this.currentTargetId = elementId;
      this.activeElement = el;
      el.classList.add("ng-active-highlight");
      if (el.tagName === "LI") el.classList.add("active-pt");

      try {
        el.scrollIntoView({ block: "nearest", behavior: "smooth" });
      } catch {}

      const br = board.getBoundingClientRect();
      const er = el.getBoundingClientRect();
      const relX = er.left - br.left + board.scrollLeft + Math.min(22, Math.max(10, er.width * 0.14));
      const relY = er.top - br.top + board.scrollTop + er.height * 0.5;
      this._placeDot(relX, relY);
      return el;
    }

    pointToNormalizedBox(bbox) {
      const { board } = this._els();
      if (!board || !bbox) return;
      this.currentBBox = bbox;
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
        el = this.pointToElement(seg.target_element_id);
      }
      if (!el && seg.bbox) {
        this.pointToNormalizedBox(seg.bbox);
      }
      return el;
    }

    reposition() {
      if (this.currentTargetId) {
        const el = this.pointToElement(this.currentTargetId);
        if (el) return;
      }
      if (this.currentBBox) {
        this.pointToNormalizedBox(this.currentBBox);
      }
    }
  }

  window.PointerEngine = new LivePointerEngine();
})();
