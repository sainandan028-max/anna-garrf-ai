/* Anna GARRF AI — Persistent Reusable Lecture Library (IndexedDB v2 + Local Backend Sync) */
(() => {
  const SCHEMA_VERSION = "2.0";

  function escHtml(s) {
    return String(s ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function formatDuration(sec) {
    const s = Math.max(0, Math.round(Number(sec) || 0));
    const m = Math.floor(s / 60);
    const rem = s % 60;
    return m > 0 ? `~${m}m ${String(rem).padStart(2, "0")}s` : `~${rem}s`;
  }

  function formatBytes(bytes) {
    const b = Math.max(0, Number(bytes) || 0);
    if (b < 1024) return `${b} B`;
    if (b < 1024 * 1024) return `${(b / 1024).toFixed(1)} KB`;
    return `${(b / (1024 * 1024)).toFixed(2)} MB`;
  }

  function formatDate(iso) {
    if (!iso) return "—";
    try {
      const d = new Date(iso);
      return d.toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
    } catch {
      return String(iso).slice(0, 10);
    }
  }

  function sanitizeNoSecrets(obj) {
    if (!obj || typeof obj !== "object") return obj;
    const copy = Array.isArray(obj) ? obj.map(sanitizeNoSecrets) : {};
    if (!Array.isArray(obj)) {
      for (const [k, v] of Object.entries(obj)) {
        if (/^(api_key|apiKey|password|secret|token|authorization)$/i.test(k)) continue;
        copy[k] = sanitizeNoSecrets(v);
      }
    }
    return copy;
  }

  class LectureLibraryManager {
    constructor() {
      this.persistenceMode = "browser_indexeddb";
      this.lecturesCache = [];
    }

    async _apiFetch(path, options) {
      return (window.ngApiFetch || fetch)(path, options);
    }

    async saveFromLesson(lesson, preparedSlides = [], extra = {}) {
      if (!lesson || !lesson.lesson_id || !Array.isArray(lesson.slides)) return null;
      const now = new Date().toISOString();
      const libMatch =
        Array.isArray(window.LIB) && window.LIB.length
          ? window.LIB.find((d) => d.name === lesson.source_filename || (window.LIBACT >= 0 && window.LIB[window.LIBACT] === d))
          : null;

      const existing = (await window.StudioDB?.loadLecture?.(lesson.lesson_id)) || null;
      const rec = {
        lecture_id: lesson.lesson_id,
        schema_version: SCHEMA_VERSION,
        title: lesson.lesson_title || "Untitled Lecture",
        source_doc_id: lesson.source_doc_id || "",
        source_filename: lesson.source_filename || (libMatch && libMatch.name) || "",
        source_file_type: lesson.source_file_type || (lesson.workflow === "pptx_teaching" ? "pptx" : "pdf"),
        source_checksum: lesson.doc_checksum || lesson.source_checksum || "",
        lib_doc_id: (libMatch && libMatch.id) || (existing && existing.lib_doc_id) || "",
        workflow: lesson.workflow || "pdf_to_ppt",
        generation_mode: lesson.generation_mode || "structured_fallback",
        slide_count: lesson.slides.length,
        audience_level: lesson.audience_level || "ug",
        teaching_style: lesson.teaching_style || "indian",
        theme: lesson.theme || "garrf_institutional",
        custom_instructions: lesson.custom_instructions || "",
        estimated_duration_seconds: lesson.estimated_duration_seconds || Math.max(60, (lesson.estimated_duration_minutes || 10) * 60),
        status: lesson.slides.length > 0 ? "prepared" : "draft",
        lesson_plan: sanitizeNoSecrets(lesson),
        prepared_narration: sanitizeNoSecrets(preparedSlides || []),
        created_at: (existing && existing.created_at) || lesson.created_at || now,
        updated_at: now,
        last_opened_at: extra.last_opened_at || (existing && existing.last_opened_at) || now,
        checkpoint: (existing && existing.checkpoint) || { slide_index: 0, segment_index: 0, elapsed_ms: 0, status: "ready" },
      };

      if (window.StudioDB && typeof window.StudioDB.saveLecture === "function") {
        await window.StudioDB.saveLecture(rec);
      }
      return rec;
    }

    async updateCheckpoint(lectureId, checkpoint) {
      if (!lectureId || !window.StudioDB?.loadLecture) return;
      const rec = await window.StudioDB.loadLecture(lectureId);
      if (!rec) return;
      rec.checkpoint = {
        slide_index: Number(checkpoint.slide_index) || 0,
        segment_index: Number(checkpoint.segment_index) || 0,
        elapsed_ms: Number(checkpoint.elapsed_ms) || 0,
        status: checkpoint.status || "ready",
      };
      rec.last_opened_at = new Date().toISOString();
      await window.StudioDB.saveLecture(rec);
    }

    async listAll() {
      const merged = new Map();
      const localRows = (window.StudioDB?.loadLectures ? await window.StudioDB.loadLectures() : []) || [];
      for (const r of localRows) {
        if (r && r.lecture_id) merged.set(r.lecture_id, r);
      }

      try {
        const res = await this._apiFetch("/api/lectures");
        if (res.ok) {
          const data = await res.json();
          this.persistenceMode =
            data.persistence_mode === "local_disk_json"
              ? "Browser IndexedDB + Local Server Disk"
              : "Browser IndexedDB (session-only on cloud server)";
          for (const s of data.lectures || []) {
            if (!merged.has(s.lesson_id)) {
              merged.set(s.lesson_id, {
                lecture_id: s.lesson_id,
                schema_version: s.schema_version || SCHEMA_VERSION,
                title: s.lesson_title,
                source_doc_id: s.source_doc_id,
                source_filename: s.source_filename,
                source_file_type: s.source_file_type,
                source_checksum: s.source_checksum,
                workflow: s.workflow,
                generation_mode: s.generation_mode,
                slide_count: s.slide_count,
                audience_level: s.audience_level,
                teaching_style: s.teaching_style,
                theme: s.theme,
                custom_instructions: s.custom_instructions || "",
                estimated_duration_seconds: s.estimated_duration_seconds || (s.estimated_duration_minutes || 10) * 60,
                status: "prepared",
                created_at: s.created_at,
                updated_at: s.updated_at,
                last_opened_at: s.updated_at,
                checkpoint: { slide_index: 0, segment_index: 0, elapsed_ms: 0, status: "ready" },
                _serverOnly: true,
              });
            }
          }
        }
      } catch {
        this.persistenceMode = "Browser IndexedDB (offline-safe)";
      }

      this.lecturesCache = [...merged.values()].sort((a, b) =>
        String(b.last_opened_at || b.updated_at || "").localeCompare(String(a.last_opened_at || a.updated_at || ""))
      );
      return this.lecturesCache;
    }

    async openLecture(lectureId, resumeFromCheckpoint = false) {
      let rec = window.StudioDB?.loadLecture ? await window.StudioDB.loadLecture(lectureId) : null;
      let lesson = rec && rec.lesson_plan ? rec.lesson_plan : null;
      let preparedSlides = rec && Array.isArray(rec.prepared_narration) ? rec.prepared_narration : [];

      if (!lesson) {
        try {
          const res = await this._apiFetch(`/api/lectures/${encodeURIComponent(lectureId)}`);
          if (!res.ok) throw new Error("Saved lecture could not be loaded from server.");
          lesson = await res.json();
          rec = await this.saveFromLesson(lesson, []);
        } catch (err) {
          if (typeof window.toast === "function") window.toast("Could not open lecture: " + err.message, 5000);
          return false;
        }
      }

      // Validate schema integrity cleanly
      if (!lesson || !Array.isArray(lesson.slides) || !lesson.slides.length) {
        if (typeof window.toast === "function") {
          window.toast("This saved lecture appears incomplete or corrupted.", 5000);
        }
        return false;
      }

      // Link matching original source document if still present in browser library (without forcing regeneration!)
      if (Array.isArray(window.LIB) && window.LIB.length) {
        const idx = window.LIB.findIndex(
          (d) =>
            (rec.lib_doc_id && d.id === rec.lib_doc_id) ||
            (rec.source_filename && d.name === rec.source_filename)
        );
        if (idx >= 0 && typeof window.activateDoc === "function") {
          await window.activateDoc(idx, true, true);
        } else if (rec.source_filename && typeof window.toast === "function") {
          window.toast(
            `Opened prepared lecture directly. Original file "${rec.source_filename}" is not currently attached in the browser library — blackboard teaching still replays without AI regeneration.`,
            5500
          );
        }
      }

      const startSlideIdx = resumeFromCheckpoint && rec.checkpoint ? rec.checkpoint.slide_index || 0 : 0;
      const startSegmentIdx = resumeFromCheckpoint && rec.checkpoint ? rec.checkpoint.segment_index || 0 : 0;

      // Also sync activeLesson on NextGenBridge without triggering ANY LLM regeneration!
      const bridgeState = window.AnnaNextGenBridge?.getState?.();
      if (bridgeState) {
        bridgeState.activeLesson = lesson;
        bridgeState.activeDocId = lesson.source_doc_id || bridgeState.activeDocId;
      }
      if (typeof window.updateArtifactBar === "function") {
        window.updateArtifactBar(lesson);
      }

      if (window.AnnaTeachingController) {
        await window.AnnaTeachingController.loadLesson(
          lesson,
          window.AnnaNextGenBridge?.getSessionId?.() || lesson.session_id || "default",
          {
            preparedSlides,
            startSlideIdx,
            startSegmentIdx,
            skipLibrarySave: true,
          }
        );
        rec.last_opened_at = new Date().toISOString();
        if (window.StudioDB?.saveLecture) await window.StudioDB.saveLecture(rec);
        window.AnnaTeachingController.openClassroomAndStart(true);
      }

      const dlg = document.getElementById("ngLibraryDlg");
      if (dlg && dlg.open) dlg.close();
      return true;
    }

    async renameLecture(lectureId, currentTitle) {
      const next = window.prompt("Enter new lecture title:", currentTitle || "");
      if (!next || !next.trim()) return;
      const trimmed = next.trim().slice(0, 160);
      const rec = window.StudioDB?.loadLecture ? await window.StudioDB.loadLecture(lectureId) : null;
      if (rec) {
        rec.title = trimmed;
        if (rec.lesson_plan) rec.lesson_plan.lesson_title = trimmed;
        rec.updated_at = new Date().toISOString();
        await window.StudioDB.saveLecture(rec);
      }
      try {
        await this._apiFetch(`/api/lectures/${encodeURIComponent(lectureId)}`, {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ lesson_title: trimmed }),
        });
      } catch {}
      await this.renderLibrary();
    }

    async editInstructions(lectureId, currentInstr) {
      const next = window.prompt("Update saved lecturer instructions for this lecture:", currentInstr || "");
      if (next === null) return;
      const trimmed = next.trim().slice(0, 2000);
      const rec = window.StudioDB?.loadLecture ? await window.StudioDB.loadLecture(lectureId) : null;
      if (rec) {
        rec.custom_instructions = trimmed;
        if (rec.lesson_plan) rec.lesson_plan.custom_instructions = trimmed;
        rec.updated_at = new Date().toISOString();
        await window.StudioDB.saveLecture(rec);
      }
      try {
        await this._apiFetch(`/api/lectures/${encodeURIComponent(lectureId)}`, {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ custom_instructions: trimmed }),
        });
      } catch {}
      if (typeof window.toast === "function") window.toast("Instructions saved. Regenerate explicitly if you want new explanations.");
      await this.renderLibrary();
    }

    async exportLectureJson(lectureId) {
      let rec = window.StudioDB?.loadLecture ? await window.StudioDB.loadLecture(lectureId) : null;
      if (!rec || !rec.lesson_plan) {
        try {
          const r = await this._apiFetch(`/api/lectures/${encodeURIComponent(lectureId)}`);
          if (r.ok) rec = await this.saveFromLesson(await r.json(), []);
        } catch {}
      }
      if (!rec) return;
      const pkg = sanitizeNoSecrets({ format: "ANNA-GARRF-LECTURE", ...rec });
      const blob = new Blob([JSON.stringify(pkg, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `${String(rec.title || "lecture").replace(/[^a-zA-Z0-9_-]+/g, "_").slice(0, 48)}.garrflecture.json`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    }

    async deleteLecture(lectureId, title) {
      const target = this.lecturesCache.find((x) => x.lecture_id === lectureId);
      const sharedDocs = target?.source_checksum
        ? this.lecturesCache.filter((x) => x.lecture_id !== lectureId && x.source_checksum === target.source_checksum)
        : target?.source_filename
        ? this.lecturesCache.filter((x) => x.lecture_id !== lectureId && x.source_filename === target.source_filename)
        : [];
      const sharedNote = sharedDocs.length
        ? `\n\n${sharedDocs.length} other saved lecture(s) share the same source document and will NOT be affected.`
        : "";
      const ok = window.confirm(
        `Delete saved lecture "${title}"?\n\n` +
        `Will remove: prepared teaching explanations, board notes, pointer targets, checkpoint, and server copy.\n` +
        `Will keep safe: your original PDF/PPTX file on your computer.` +
        sharedNote
      );
      if (!ok) return;
      const deletedLocal = window.StudioDB?.delLecture ? await window.StudioDB.delLecture(lectureId) : true;
      let deletedServer = true;
      try {
        const res = await this._apiFetch(`/api/lectures/${encodeURIComponent(lectureId)}`, { method: "DELETE" });
        if (!res.ok && res.status !== 404) deletedServer = false;
      } catch {
        deletedServer = true; // Offline local-only deletion still valid
      }
      if (!deletedLocal && !deletedServer) {
        if (typeof window.toast === "function") window.toast("Could not delete lecture — please retry.", 5000);
        return;
      }
      // If deleted lecture is currently loaded in controller, detach it cleanly
      const ctrl = window.AnnaTeachingController;
      if (ctrl?.lesson?.lesson_id === lectureId) {
        ctrl.cancelAllAudio();
        ctrl.clearTempCaches?.();
        ctrl.lesson = null;
        ctrl.preparedSlides = [];
      }
      await this.renderLibrary();
      if (typeof window.toast === "function") window.toast(`Deleted "${title}" and cleaned its saved records.`);
    }

    async clearDisposableCache() {
      window.ngClearStudioTtsCache?.();
      window.AnnaTeachingController?.clearTempCaches?.();
      await this.updateStorageBar();
      window.toast?.("Temporary audio & visual preview caches cleared. Saved lectures remain safe.");
    }

    async updateStorageBar() {
      const el = document.getElementById("ngLibStorageSummary");
      if (!el || !window.StudioDB?.getStorageSummary) return;
      try {
        const s = await window.StudioDB.getStorageSummary();
        const quotaPart =
          s.usageBytes != null && s.quotaBytes != null
            ? ` · Browser estimate: ${formatBytes(s.usageBytes)} / ${formatBytes(s.quotaBytes)}`
            : "";
        el.textContent = `Saved lectures: ${s.lectureCount} (${formatBytes(s.lectureBytes)})${quotaPart}`;
      } catch {
        el.textContent = "Browser storage estimate unavailable.";
      }
    }

    showDetails(rec) {
      const lines = [
        `Title: ${rec.title}`,
        `Lecture ID: ${rec.lecture_id} (Schema v${rec.schema_version || SCHEMA_VERSION})`,
        `Source File: ${rec.source_filename || "Unknown"} (${String(rec.source_file_type || "").toUpperCase()})`,
        `Mode: ${rec.workflow === "pptx_teaching" ? "Preserved Original PPTX" : rec.generation_mode === "ai_generated" ? "AI Generated Presentation" : "Structured Draft (No AI)"}`,
        `Slides: ${rec.slide_count} | Level: ${String(rec.audience_level || "ug").toUpperCase()}`,
        `Estimated Duration: ${formatDuration(rec.estimated_duration_seconds)}`,
        `Checksum (SHA-256): ${rec.source_checksum ? rec.source_checksum.slice(0, 20) + "…" : "—"}`,
        `Custom Instructions: ${rec.custom_instructions || "(None)"}`,
        `Saved Checkpoint: Slide ${(rec.checkpoint?.slide_index || 0) + 1}`,
        `Last Opened: ${formatDate(rec.last_opened_at)}`,
      ];
      window.alert(lines.join("\n"));
    }

    async renderLibrary() {
      const listEl = document.getElementById("ngLibList");
      const modeNote = document.getElementById("ngLibPersistenceNote");
      const searchVal = (document.getElementById("ngLibSearch")?.value || "").trim().toLowerCase();
      if (!listEl) return;

      const all = await this.listAll();
      await this.updateStorageBar();
      if (modeNote) {
        modeNote.textContent = `Storage: ${this.persistenceMode} · Prepared lectures replay directly without AI regeneration. API keys are never saved.`;
      }

      const filtered = all.filter(
        (r) =>
          !searchVal ||
          String(r.title || "").toLowerCase().includes(searchVal) ||
          String(r.source_filename || "").toLowerCase().includes(searchVal)
      );

      if (!filtered.length) {
        listEl.innerHTML =
          `<div class="ws-empty-state">` +
          `<svg class="ico ico-xl ico-gold" aria-hidden="true"><use href="#i-library"/></svg>` +
          `<b>No saved lectures yet</b>` +
          `<p>Prepared lectures appear here after saving so you can resume and replay them directly without regenerating.</p>` +
          `<button type="button" class="pri" id="libEmptyPrepBtn"><svg class="ico"><use href="#i-grad"/></svg> Prepare Your First Lecture</button>` +
          `</div>`;
        listEl.querySelector("#libEmptyPrepBtn")?.addEventListener("click", () => {
          const dlg = document.getElementById("ngLibraryDlg");
          if (dlg && dlg.open) dlg.close();
          window.AppNav?.go?.("teaching");
        });
        return;
      }

      const ic = (name) => `<svg class="ico" aria-hidden="true"><use href="#i-${name}"/></svg>`;
      listEl.innerHTML = filtered
        .map((r) => {
          const modePill =
            r.workflow === "pptx_teaching"
              ? `<span class="ng-art-pill orig">Original PPTX</span>`
              : r.generation_mode === "ai_generated"
                ? `<span class="ng-art-pill gen">Generated PPT</span>`
                : `<span class="ng-art-pill draft">Structured Draft</span>`;
          const hasResume = r.checkpoint && (r.checkpoint.slide_index > 0 || r.checkpoint.segment_index > 0);
          return `
            <div class="ng-lib-card" data-lecture-id="${escHtml(r.lecture_id)}">
              <div class="row" style="justify-content:space-between;align-items:center">
                <b style="color:#f4efe4;font-size:13.5px">${escHtml(r.title)}</b>
                ${modePill}
              </div>
              <div class="ng-lib-meta">
                <span>${ic("file")} ${escHtml(r.source_filename || "Source document")}</span>
                <span>${ic("layers")} ${escHtml(r.slide_count)} slides</span>
                <span>${ic("grad")} ${escHtml(String(r.audience_level || "ug").toUpperCase())}</span>
                <span>${ic("clock")} ${escHtml(formatDuration(r.estimated_duration_seconds))}</span>
                ${r.lesson_plan ? `<span>${escHtml(formatBytes(new Blob([JSON.stringify(r)]).size))}</span>` : ""}
                <span>${escHtml(formatDate(r.last_opened_at || r.updated_at))}</span>
              </div>
              ${r.custom_instructions ? `<div class="note" style="color:#d6cfc0;font-style:italic">“${escHtml(r.custom_instructions.slice(0, 120))}${r.custom_instructions.length > 120 ? "…" : ""}”</div>` : ""}
              <div class="row" style="gap:5px;flex-wrap:wrap;margin-top:2px">
                <button type="button" class="pri" data-act="play" data-id="${escHtml(r.lecture_id)}">${ic("play")} Play</button>
                ${hasResume ? `<button type="button" data-act="resume" data-id="${escHtml(r.lecture_id)}">${ic("repeat")} Resume S${(r.checkpoint.slide_index || 0) + 1}</button>` : ""}
                <button type="button" data-act="details" data-id="${escHtml(r.lecture_id)}">${ic("info")} Details</button>
                <button type="button" data-act="rename" data-id="${escHtml(r.lecture_id)}">${ic("edit")} Rename</button>
                <button type="button" data-act="instr" data-id="${escHtml(r.lecture_id)}">${ic("note")} Instructions</button>
                <button type="button" data-act="export" data-id="${escHtml(r.lecture_id)}">${ic("download")} Export</button>
                <button type="button" class="warn" data-act="delete" data-id="${escHtml(r.lecture_id)}">${ic("trash")} Delete</button>
              </div>
            </div>`;
        })
        .join("");

      listEl.querySelectorAll("button[data-act]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const id = btn.dataset.id;
          const act = btn.dataset.act;
          const rec = filtered.find((x) => x.lecture_id === id);
          if (!rec) return;
          if (act === "play") this.openLecture(id, false);
          else if (act === "resume") this.openLecture(id, true);
          else if (act === "details") this.showDetails(rec);
          else if (act === "rename") this.renameLecture(id, rec.title);
          else if (act === "instr") this.editInstructions(id, rec.custom_instructions);
          else if (act === "export") this.exportLectureJson(id);
          else if (act === "delete") this.deleteLecture(id, rec.title);
        });
      });
    }

    openModal() {
      if (window.AppNav && typeof window.AppNav.go === "function") {
        window.AppNav.go("library");
        return;
      }
      const dlg = document.getElementById("ngLibraryDlg");
      if (!dlg) return;
      this.renderLibrary();
      dlg.showModal();
    }

    wireUI() {
      document.getElementById("ngLibraryBtn")?.addEventListener("click", () => this.openModal());
      document.getElementById("ocOpenLibBtn")?.addEventListener("click", () => {
        document.getElementById("ocToolsDrop")?.classList.remove("on");
        this.openModal();
      });
      document.getElementById("ngLibRefreshBtn")?.addEventListener("click", () => this.renderLibrary());
      document.getElementById("ngLibSearch")?.addEventListener("input", () => this.renderLibrary());
      document.getElementById("ngLibImportBtn")?.addEventListener("click", () => {
        document.getElementById("restoreModuleFile")?.click();
      });
      document.getElementById("ngLibClearCacheBtn")?.addEventListener("click", () => {
        this.clearDisposableCache();
      });
    }
  }

  window.LectureLibrary = new LectureLibraryManager();
  window.addEventListener("DOMContentLoaded", () => {
    window.LectureLibrary.wireUI();
  });
})();
