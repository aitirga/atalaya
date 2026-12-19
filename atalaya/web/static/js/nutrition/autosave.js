import { html, useLayoutEffect, useRef, useState } from "../../vendor/preact-htm.js";

export function captureKey() {
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), (v) => v.toString(16).padStart(2, "0")).join("");
}

// One logical record per editor. Coalesce typing and slider events, and serialize
// writes so a slow request can never arrive after a newer version.
export function writer(write, notify, initialId) {
  const key = captureKey();
  let id = initialId, pending, running, timer;
  async function drain() {
    while (pending) {
      const row = pending;
      pending = null;
      try {
        const response = await write({ key, row: { ...row, id } });
        id = response.id;
      } catch (e) {
        // Validation errors must be corrected, not retried on every attempt to close.
        if (e.status !== 400) pending ||= row;
        notify({ id, error: e.message || "Sin conexión" });
        return false;
      }
    }
    notify({ id });
    return true;
  }
  function flush() {
    clearTimeout(timer);
    if (!running && pending) {
      notify({ id, saving: true });
      running = drain().finally(() => { running = null; });
    }
    return running || Promise.resolve(true);
  }
  function enqueue(row) {
    pending = row;
    notify({ id, saving: true });
    clearTimeout(timer);
    timer = setTimeout(flush, 320);
  }
  return { enqueue, flush };
}

// A null draft is incomplete. Never overwrite the last valid record with it.
export function useAutosave({ api, editor, draft, id, skipInitial = true }) {
  const [state, set] = useState({ id });
  const session = useRef();
  const first = useRef(true);
  if (!session.current) session.current = writer((params) => api("autosave", params), set, id);
  const { enqueue, flush } = session.current;
  const snapshot = JSON.stringify(draft);
  useLayoutEffect(() => {
    if (draft && (!first.current || !skipInitial)) enqueue(draft);
    first.current = false;
  }, [snapshot]);
  useLayoutEffect(() => {
    if (editor) editor.current = flush;
    const hidden = () => { if (document.hidden) flush(); };
    document.addEventListener("visibilitychange", hidden);
    addEventListener("pagehide", flush);
    addEventListener("online", flush);
    return () => {
      if (editor?.current === flush) editor.current = null;
      document.removeEventListener("visibilitychange", hidden);
      removeEventListener("pagehide", flush);
      removeEventListener("online", flush);
      flush();
    };
  }, []);
  const status = state.error
    ? html`<div class="nu-error" role="alert">No se ha guardado · ${state.error}
        <button type="button" class="nu-link" onClick=${() => { if (draft) enqueue(draft); flush(); }}>Reintentar</button></div>`
    : html`<small class="nu-autosave" role="status">${state.saving ? "Guardando…" : !draft ? "Completa los datos para guardar" : state.id ? "Guardado" : "Guardado automático"}</small>`;
  return { ...state, status, flush };
}

export function validMeal(row, energy) {
  return !!(row.name?.trim() && row.parts.length && row.parts.length <= 40 &&
    row.parts.every((p) => p.name?.trim() && p.grams >= 0.1 && p.grams <= 10000 &&
      (!energy || (p.kcal != null && p.kcal >= 0 && p.kcal <= 1000 &&
        ["fat", "protein", "carbs"].every((k) => p[k] == null || (p[k] >= 0 && p[k] <= 100))))));
}
