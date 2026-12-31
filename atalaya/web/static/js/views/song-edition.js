// Private rehearsal drafts. Editing is immediate on this device. "Guardar" is the only
// operation that changes the arrangement in the house, and it checks its own revision.
import { useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { fromSheet, samePlan, validPlan } from "../songs-arrangement.js";
import { readPref, writePref } from "../store.js";
import { songsApi } from "./songs.js";

// The last saved rehearsal can survive a reload of this tab. Only an edited draft
// stays after closing it. Never cache the library, photos, lyrics or audio.
const recent = new Map();
const SESSION = "atalaya.songs.lastRehearsal";
const draftKey = (id) => `songs.rehearsal.${id}`;
function remember(id, response, meta) {
  recent.delete(id);
  recent.set(id, response);
  if (recent.size > 8) recent.delete(recent.keys().next().value);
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
      const id = /^#\/casa\/tools\/canciones\/([0-9a-f]{12})\/ensayo$/.exec(location.hash)?.[1];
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
  return local;
}

export function useEdition(id, song, rhythm, notation) {
  const key = draftKey(id), path = `/${id}/arrangement`;
  const meta = { title: song.title, notation };
  const [view, draw] = useState({ status: "loading" });
  const doc = useRef({ past: [], future: [], stamp: 0, mounted: true }).current;
  const show = () => {
    if (!doc.mounted) return;
    draw({
      plan: doc.plan, selected: doc.selected, ai: doc.ai && !doc.offline, status: doc.status, info: doc.info,
      offline: doc.offline, removed: doc.conflict && !doc.conflict.arrangement,
      canUndo: !!doc.past.length, canRedo: !!doc.future.length, conflict: !!doc.conflict,
      error: doc.error, unsaved: doc.unsaved, saving: doc.saving,
    });
  };
  const keep = () => {
    doc.unsaved = doc.plan !== doc.saved;
    const value = doc.unsaved ? JSON.stringify({ ...meta, plan: doc.plan, rev: doc.rev, selected: doc.selected }) : null;
    // A reply from this tab must never erase a later draft written in another.
    if (value || doc.stored === readPref(key)) writePref(key, value);
    doc.stored = value;
    doc.status = !value ? "Guardado" : readPref(key) === value ? "Borrador en este dispositivo" : "Sin guardar en este dispositivo";
    show();
  };
  const load = async () => {
    doc.status = "loading";
    doc.error = "";
    show();
    let response;
    try {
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
      doc.status = "Sin guardar";
    } else {
      doc.error = "No hay una copia de este ensayo. Vuelve a abrir la canción cuando tengas conexión.";
      doc.status = "failed";
      show();
      return;
    }
    doc.selected = doc.plan.parts.find((part) => part.id === draft?.selected)?.id || doc.plan.parts[0].id;
    doc.unsaved = doc.plan !== doc.saved;
    show();
  };
  useEffect(() => {
    load();
    const lost = () => { doc.offline = true; show(); };
    const reconnect = async (event) => {
      if ((event.type === "pageshow" && !event.persisted) || document.hidden || !navigator.onLine ||
          !doc.plan || doc.saving || doc.conflict || doc.checking) return;
      doc.checking = true;
      const revision = doc.rev;
      try {
        const response = await songsApi(path);
        if (!doc.mounted || doc.rev !== revision || doc.saving || doc.conflict) return;
        remember(id, response, meta);
        doc.ai = response.ai;
        if (doc.offline) doc.error = "";
        doc.offline = false;
        if (samePlan(doc.plan, response.arrangement)) {
          doc.rev = response.rev;
          doc.saved = doc.plan;
          keep();
          return;
        }
        if (response.rev !== revision) doc.conflict = response;
        show();
      } catch (error) {
        if (error.status && error.status < 500) doc.error = error.message;
        else doc.offline = true;
        show();
      } finally { doc.checking = false; }
    };
    const events = ["online", "atalaya:online", "pageshow"];
    for (const event of events) addEventListener(event, reconnect);
    addEventListener("offline", lost);
    document.addEventListener("visibilitychange", reconnect);
    return () => {
      doc.mounted = false;
      for (const event of events) removeEventListener(event, reconnect);
      removeEventListener("offline", lost);
      document.removeEventListener("visibilitychange", reconnect);
    };
  }, []);
  const select = (ident) => { doc.selected = ident; show(); };
  const snapshot = () => ({ plan: doc.plan, selected: doc.selected });
  const take = ({ plan, selected }) => {
    doc.plan = plan;
    doc.selected = selected;
    doc.error = "";
    doc.info = null;
    keep();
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
  const save = async () => {
    if (!doc.unsaved || doc.saving || doc.conflict) return;
    const sent = doc.plan, before = doc.stored;
    doc.saving = true;
    doc.error = "";
    show();
    try {
      const saved = await songsApi(path, "PUT", { rev: doc.rev, arrangement: sent });
      remember(id, saved, meta);
      if (!doc.mounted) {
        if (before && before === readPref(key)) writePref(key, null);
        return;
      }
      doc.rev = saved.rev;
      doc.offline = false;
      doc.saved = sent;
      doc.info = null;
      keep();
    } catch (error) {
      if (error.answer?.stale) {
        doc.conflict = error.answer;
        remember(id, error.answer, meta);
      } else {
        doc.offline = !error.status;
        doc.error = error.status ? error.message : "Sin conexión. Vuelve a pulsar Guardar cuando recuperes la red.";
      }
    } finally {
      doc.saving = false;
      show();
    }
  };
  const resolve = (mine) => {
    const { rev, arrangement } = doc.conflict;
    doc.rev = rev;
    doc.saved = arrangement;
    doc.conflict = null;
    doc.offline = false;
    if (mine || !arrangement) keep(); // a second, explicit Save is required
    else change(arrangement, arrangement.parts[0].id);
  };
  return {
    ...view, load, select, change, save, resolve, read: () => doc.plan,
    undo: () => step("past", "future"), redo: () => step("future", "past"),
  };
}
