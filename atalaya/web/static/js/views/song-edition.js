// Edits are durable locally before any network request. A mere visit, a MIDI take
// under review and an A/B preview never start a save.
import { useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { fromSheet, samePlan, validPlan } from "../songs-arrangement.js";
import { readPref, writePref } from "../store.js";
import { songsApi } from "./songs.js";

// The last saved rehearsal can survive a reload of this tab. Only an edited draft
// stays after closing it. Never cache the library, photos, lyrics or audio.
const recent = new Map();
const SESSION = "atalaya.songs.lastRehearsal";
const AUTO = "songs.rehearsalAuto";
const SAVE_MS = 850;
const editing = new Set();
const writing = new Map();
const draftKey = (id) => `songs.rehearsal.${id}`;
const practiceKey = (id) => `songs.practice.${id}`;
export function lastPractice(id) {
  try { return JSON.parse(readPref(practiceKey(id))); }
  catch { return null; }
}
export function rememberPractice(id, settings) {
  writePref(practiceKey(id), JSON.stringify(settings));
}

// Wait for an earlier editor of the same song in this tab before loading it again.
function track(id, request) {
  const task = request.finally(() => { if (writing.get(id) === task) writing.delete(id); });
  writing.set(id, task);
  return task;
}

// Returning straight to the stage can overlap the last save on editor unmount.
// Never send the stage's temporary levels back to the rehearsal.
export async function savedForStage(id) {
  if (writing.has(id)) await writing.get(id);
  const { arrangement } = await songsApi(`/${id}/arrangement`);
  if (arrangement && !validPlan(arrangement)) throw new Error("Arreglo no válido");
  return arrangement;
}

// A tab can leave Ensayo while offline. Only resume drafts explicitly queued by
// automatic saving. The server checks the revision even for these background PUTs.
export function resumeRehearsals() {
  if (!navigator.onLine || readPref(AUTO) === "off") return;
  let keys;
  try { keys = Object.keys(localStorage); } catch { return; }
  for (const name of keys) {
    const id = /^atalaya\.songs\.rehearsal\.([0-9a-f]{12})$/.exec(name)?.[1];
    if (!id || editing.has(id) || writing.has(id)) continue;
    const key = draftKey(id), raw = readPref(key), draft = editionOf(raw);
    if (draft?.pending !== true || draft.hold) continue;
    track(id, songsApi(`/${id}/arrangement`, "PUT", { rev: draft.rev, arrangement: draft.plan }).then((saved) => {
      remember(id, saved);
      if (raw === readPref(key)) writePref(key, null);
    }).catch(() => { /* Keep it for a retry or a conflict decision in the editor. */ }));
  }
}
addEventListener("online", resumeRehearsals);
addEventListener("atalaya:online", resumeRehearsals);

function remember(id, response, meta) {
  recent.delete(id);
  recent.set(id, response);
  if (recent.size > 8) recent.delete(recent.keys().next().value);
  if (!meta) return; // A background sync must not replace the song open in this tab.
  try {
    if (response.arrangement) {
      sessionStorage.setItem(SESSION, JSON.stringify({ ...meta, id, rev: response.rev, plan: response.arrangement }));
    } else if (JSON.parse(sessionStorage.getItem(SESSION))?.id === id) sessionStorage.removeItem(SESSION);
  } catch { /* The in-memory copy still works when storage is disabled. */ }
}

function editionOf(raw) {
  try {
    const draft = JSON.parse(raw);
    if (Number.isSafeInteger(draft?.rev) && draft.rev >= 0 && validPlan(draft.plan)) return draft;
  } catch { /* No draft or an old format. */ }
  return null;
}

function lastSaved(id) {
  try {
    const last = editionOf(sessionStorage.getItem(SESSION));
    if (last?.id === id) return last;
  } catch { /* No session storage. */ }
  return null;
}

// A direct link opened from the service worker cannot rely on the house snapshot.
// Keep the same editor mounted through reconnection, including any running audio.
export function useOfflineRehearsal(waiting) {
  const [local, setLocal] = useState(null);
  useEffect(() => {
    const follow = () => {
      const id = /^#\/casa\/tools\/canciones\/([0-9a-f]{12})(?:\/ensayo)?$/.exec(location.hash)?.[1];
      setLocal((current) => {
        if (current?.id === id) return current;
        if (!waiting || !id) return null;
        const copy = editionOf(readPref(draftKey(id))) || lastSaved(id);
        if (!copy) return null;
        const title = typeof copy.title === "string" && copy.title || "Ensayo";
        return { id, title, notation: copy.notation === "latin" ? "latin" : "english" };
      });
    };
    follow();
    addEventListener("hashchange", follow);
    return () => removeEventListener("hashchange", follow);
  }, [waiting]);
  // Both links already name the full sheet. Keep this URL when dismissing
  // the fallback. A second hashchange during reconnect could reopen it.
  return local && { ...local, openSheet: (event) => {
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    setLocal(null);
  } };
}

export function useEdition(id, song, rhythm, notation, practice) {
  const key = draftKey(id), path = `/${id}/arrangement`;
  const meta = { title: song.title, notation };
  const [view, draw] = useState({ status: "loading" });
  const doc = useRef({ past: [], future: [], stamp: 0, mounted: true }).current;
  doc.auto ??= readPref(AUTO) !== "off";
  const show = () => {
    if (!doc.mounted) return;
    draw({
      plan: doc.plan, selected: doc.selected, ai: doc.ai && !doc.offline, status: doc.status, info: doc.info,
      offline: doc.offline, removed: doc.conflict && !doc.conflict.arrangement,
      canUndo: !!doc.past.length, canRedo: !!doc.future.length, conflict: !!doc.conflict,
      error: doc.error, unsaved: doc.unsaved, saving: doc.saving,
      auto: doc.auto, hold: doc.hold,
    });
  };
  const pending = () => doc.auto && doc.started && doc.unsaved && !doc.hold && !doc.conflict;
  const retry = () => {
    clearTimeout(doc.retry);
    if (doc.mounted && pending() && navigator.onLine) {
      doc.delay = Math.min(30000, (doc.delay || 2000) * 2);
      doc.retry = setTimeout(() => doc.reconnect(), doc.delay);
    }
  };
  const schedule = () => {
    clearTimeout(doc.timer);
    if (!pending() || !doc.mounted || doc.saving) return;
    if (doc.offline) retry();
    else doc.timer = setTimeout(flush, SAVE_MS);
  };
  const keep = (edit = false) => {
    // Undo during an open PUT can return to the previous saved value. It is
    // still a change relative to the write that has not answered yet.
    const outstanding = doc.sent || doc.unconfirmed;
    doc.unsaved = !samePlan(doc.plan, doc.saved) || (!!outstanding && !samePlan(doc.plan, outstanding));
    if (!doc.unsaved) doc.hold = false;
    const value = doc.unsaved ? JSON.stringify({ ...meta, plan: doc.plan, rev: doc.rev, selected: doc.selected,
      pending: !!pending(), hold: !!doc.hold }) : null;
    // An old response must not erase or replace a new draft in another tab.
    if ((edit && value) || doc.stored === readPref(key)) {
      writePref(key, value);
      doc.stored = value;
    }
    doc.status = !value ? "Guardado" : readPref(key) === value ? "Borrador en este dispositivo" : "Sin guardar en este dispositivo";
    schedule();
    show();
  };
  const load = async () => {
    doc.status = "loading";
    doc.error = "";
    show();
    let response;
    try {
      if (writing.has(id)) await writing.get(id);
      if (navigator.onLine) response = await songsApi(path);
    } catch (error) {
      if (error.status && error.status < 500) {
        doc.error = error.message;
        doc.status = "failed";
        show();
        return;
      }
    }
    if (!doc.mounted) return;
    doc.offline = !response;
    doc.ai = !!response?.ai;
    if (response) remember(id, response, meta);
    doc.stored = readPref(key);
    const draft = editionOf(doc.stored);
    const last = !response && lastSaved(id);
    const available = response || recent.get(id) || (last && { rev: last.rev, arrangement: last.plan });
    doc.rev = draft?.rev ?? available?.rev ?? 0;
    doc.saved = available?.arrangement;
    const same = draft && samePlan(draft.plan, doc.saved) && (!!response || draft.rev === available.rev);
    if (draft && !same) {
      doc.plan = draft.plan;
      doc.started = draft.pending === true;
      doc.hold = draft.hold === true;
      if (response && draft.rev !== response.rev) doc.conflict = response;
      doc.status = "Borrador en este dispositivo";
    } else if (doc.saved) {
      doc.rev = available.rev;
      doc.plan = doc.saved;
      doc.status = "Guardado";
      if (same && response) writePref(key, null);
    } else if (song.sections) {
      const first = fromSheet(song, rhythm);
      doc.plan = first.plan;
      doc.info = first;
      doc.status = doc.auto ? "Se guardará al tocar o editar" : "Sin guardar";
    } else {
      doc.error = "No hay una copia de este ensayo. Vuelve a abrir la canción cuando tengas conexión.";
      doc.status = "failed";
      show();
      return;
    }
    const exists = (ident) => doc.plan.parts.find((part) => part.id === ident)?.id;
    doc.selected = exists(practice?.selected) || exists(draft?.selected) || doc.plan.parts[0].id;
    doc.unsaved = doc.plan !== doc.saved;
    schedule();
    show();
  };
  useEffect(() => {
    editing.add(id);
    load();
    const lost = () => { doc.offline = true; show(); };
    const reconnect = async (event) => {
      if ((event?.type === "pageshow" && !event.persisted) || document.hidden || !navigator.onLine ||
          !doc.plan || doc.saving || doc.conflict || doc.checking) return;
      doc.checking = true;
      clearTimeout(doc.retry);
      const revision = doc.rev;
      try {
        const response = await songsApi(path);
        if (!doc.mounted || doc.rev !== revision || doc.saving || doc.conflict) return;
        remember(id, response, meta);
        doc.ai = response.ai;
        const wasOffline = doc.offline;
        if (wasOffline) doc.error = "";
        doc.offline = false;
        doc.delay = 0;
        if (samePlan(doc.plan, response.arrangement) || (doc.unconfirmed && samePlan(doc.unconfirmed, response.arrangement))) {
          doc.rev = response.rev;
          doc.saved = response.arrangement;
          doc.unconfirmed = null;
          keep();
          if (wasOffline) flush();
          return;
        }
        if (response.rev !== revision) doc.conflict = response;
        else doc.unconfirmed = null;
        // The user already waited offline. Don't reset the edit debounce on
        // every reconnect, especially when both the socket and Wi-Fi return.
        if (wasOffline && pending()) flush();
        else schedule();
        show();
      } catch (error) {
        if (error.status && error.status < 500) doc.error = error.message;
        else { doc.offline = true; retry(); }
        show();
      } finally { doc.checking = false; }
    };
    doc.reconnect = reconnect;
    const events = ["online", "atalaya:online", "pageshow"];
    for (const event of events) addEventListener(event, reconnect);
    addEventListener("offline", lost);
    document.addEventListener("visibilitychange", reconnect);
    return () => {
      doc.mounted = false;
      editing.delete(id);
      clearTimeout(doc.timer);
      clearTimeout(doc.retry);
      flush(true);
      for (const event of events) removeEventListener(event, reconnect);
      removeEventListener("offline", lost);
      document.removeEventListener("visibilitychange", reconnect);
    };
  }, []);
  const select = (ident) => { doc.selected = ident; show(); };
  const snapshot = () => ({ plan: doc.plan, selected: doc.selected, hold: doc.hold });
  const take = ({ plan, selected, hold }) => {
    doc.plan = plan;
    doc.selected = selected;
    doc.started = true;
    doc.hold = doc.hold || hold;
    doc.error = "";
    doc.info = null;
    keep(true);
  };
  const change = (plan, selected = doc.selected, stroke = null) => {
    if (plan === doc.plan) return;
    if (!stroke || stroke !== doc.stroke || Date.now() - doc.stamp > 950) {
      doc.past = [...doc.past.slice(-79), snapshot()];
    }
    doc.stamp = Date.now();
    doc.stroke = stroke;
    doc.future = [];
    take({ plan, selected });
  };
  const step = (from, to) => {
    if (!doc[from].length) return;
    doc[to].push(snapshot());
    doc.stroke = null;
    take(doc[from].pop());
  };
  const send = async (leaving) => {
    const sent = doc.plan;
    const body = { rev: doc.rev, arrangement: sent };
    doc.sent = sent;
    doc.saving = true;
    doc.error = "";
    show();
    try {
      const saved = await songsApi(path, "PUT", body, leaving && new Blob([JSON.stringify(body)]).size < 60000);
      remember(id, saved, meta);
      doc.rev = saved.rev;
      doc.offline = false;
      doc.delay = 0;
      doc.unconfirmed = null;
      doc.saved = sent;
      doc.info = null;
      doc.saving = false;
      doc.sent = null;
      keep();
      if (pending() && !doc.mounted && doc.stored === readPref(key)) await send(true);
    } catch (error) {
      if (error.answer?.stale) {
        doc.conflict = error.answer;
        remember(id, error.answer, meta);
      } else if (!error.status || error.status >= 500) {
        doc.offline = true;
        doc.unconfirmed = sent;
        doc.error = pending() ? "Sin conexión. Se guardará al recuperar la red." : "Sin conexión. Vuelve a pulsar Guardar cuando recuperes la red.";
        retry();
      } else {
        doc.error = error.message;
      }
    } finally {
      doc.sent = null;
      doc.saving = false;
      show();
    }
  };
  const save = (leaving = false) => {
    if (!doc.unsaved || doc.saving || doc.conflict) return;
    if (!doc.started || doc.hold) {
      doc.hold = false;
      doc.started = true;
      keep();
    }
    clearTimeout(doc.timer);
    clearTimeout(doc.retry);
    return track(id, send(leaving));
  };
  const flush = (leaving = false) => {
    if (pending() && !doc.offline && navigator.onLine) save(leaving);
  };
  const played = () => {
    if (!doc.unsaved || !doc.auto || doc.hold || doc.conflict || doc.saving) return;
    doc.started = true;
    keep(true);
    flush();
  };
  const automatic = (value) => {
    doc.auto = value;
    writePref(AUTO, value ? null : "off");
    if (doc.unsaved && !doc.info) { doc.started = true; keep(); }
    else {
      if (doc.info) doc.status = value ? "Se guardará al tocar o editar" : "Sin guardar";
      show();
    }
  };
  const resolve = (mine) => {
    const { rev, arrangement } = doc.conflict;
    doc.rev = rev;
    doc.saved = arrangement;
    doc.conflict = null;
    doc.unconfirmed = null;
    doc.offline = false;
    doc.hold = true; // Explicit save also required after undoing the conflict choice.
    if (mine || !arrangement) keep(true);
    else change(arrangement, arrangement.parts[0].id);
  };
  return {
    ...view, load, select, change, save, resolve, automatic, played, flush, read: () => doc.plan,
    undo: () => step("past", "future"), redo: () => step("future", "past"),
  };
}
